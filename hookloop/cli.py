from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
from pathlib import Path

from . import auth, review
from .config import load_config
from .models import Script
from .pipeline import open_store, render_with_fit, run_daily
from .providers.publishers import REGISTRY, make_publishers
from .providers.tts import make_tts
from .steps import growth
from .steps.publish import publish_post


def _cfg(args) -> dict:
    path = args.config if args.config and Path(args.config).exists() else None
    if args.config and not path and args.config != "config.yaml":
        raise SystemExit(f"config not found: {args.config}")
    return load_config(path)


def ci_report(s: dict) -> None:
    """On GitHub Actions: expose the post id to later steps and write a review card on the run page."""
    if os.environ.get("GITHUB_OUTPUT") and s.get("post_id"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"post_id={s['post_id']}\nstatus={s.get('status', '')}\n")
    if not os.environ.get("GITHUB_STEP_SUMMARY"):
        return
    pid = s.get("post_id", "")
    lines = [f"## {s.get('topic', '')} ({s.get('duration', '?')}s) — {s.get('status', '')}",
             f"**Hook:** {s.get('hook', '')}", f"**Post id:** `{pid}`",
             f"**Why this topic** ({s.get('topic_method', '')}): {s.get('topic_why', '')}", ""]
    if s.get("trend_examples"):
        lines += ["1M+ videos behind it: " + ", ".join(f"[{e['views']:,}]({e['url']})" for e in s["trend_examples"]), ""]
    script = Path(s.get("video", "")).parent / "script.json"
    if script.exists():
        d = json.loads(script.read_text())
        lines += [f"**Caption:** {d.get('caption', '')} " + " ".join("#" + h for h in d.get("hashtags", [])), "",
                  "<details><summary>Full script</summary>", ""]
        lines += [f"{i + 1}. *({seg.get('style')})* {seg.get('voiceover')}" for i, seg in enumerate(d.get("segments", []))]
        lines += ["", "</details>", ""]
    if s.get("videos"):
        lines += ["Separate copies (different handle / end-card button): " + ", ".join(sorted(s["videos"])), ""]
    if s.get("status") == "pending_review":
        lines += [f"**Watch it:** the review issue for `{pid}` links the video; or download **hookloop-{pid}** under *Artifacts*.",
                  f"**Publish it:** comment `/approve` on the review issue, or Actions → hookloop daily → Run workflow → approve: `{pid}`",
                  "Not happy with it? Do nothing; tomorrow's run makes a new one."]
    for r in s.get("results", []):
        lines.append(f"- {r['platform']}: {'ok' if r['ok'] else 'FAILED'} {r.get('url') or r.get('status', '')} "
                     f"{r.get('warning') or r.get('error') or ''}".rstrip())
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write("\n".join(lines) + "\n")


def cmd_run(args) -> None:
    s = run_daily(_cfg(args), offline=args.offline, dry_run=args.dry_run)
    ci_report(s)
    print(json.dumps(s, indent=2, default=str))


def cmd_demo(args) -> None:
    cfg = _cfg(args)
    cfg["state_dir"] = args.state or "demo_state"
    cfg["output_dir"] = args.out or "demo_output"
    if args.handle:
        cfg["handle"] = args.handle
    s = run_daily(cfg, offline=True)
    print(json.dumps(s, indent=2, default=str))


def cmd_render(args) -> None:
    cfg = _cfg(args)
    s = Script.from_dict(json.loads(Path(args.script).read_text()))
    r = render_with_fit(s, cfg, make_tts(cfg), Path(args.out))
    print(json.dumps(r, indent=2, default=str))


def cmd_approve(args) -> None:
    cfg = _cfg(args)
    if not args.dry_run and cfg.get("handle", "").strip() in ("", "@yourhandle"):
        raise SystemExit("handle is still the placeholder '@yourhandle'; set `handle` in config.yaml before publishing")
    store = open_store(cfg)
    publishers = make_publishers(cfg, store)
    if not publishers and not args.dry_run:
        # don't mark the post failed: it stays pending so it can be published once credentials exist
        raise SystemExit("no platform has credentials yet (TikTok / Instagram / YouTube secrets are empty); "
                         f"{args.post_id} stays pending. Run `hookloop doctor` to see what's missing.")
    res = publish_post(store, args.post_id, publishers, dry_run=args.dry_run)
    for r in res:
        print(f"{r.platform:10s} {'ok' if r.ok else 'FAILED':6s} {r.url or r.status} {r.warning or r.error}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"## Published `{args.post_id}`\n" + "".join(
                f"- {r.platform}: {'ok' if r.ok else 'FAILED'} {r.url or r.status} {r.warning or r.error}\n" for r in res))
    if res and not any(r.ok for r in res):
        raise SystemExit("every platform failed; see the log above")


def cmd_pending(args) -> None:
    store = open_store(_cfg(args))
    for p in store.posts(status="pending_review"):
        print(f"{p['id']}  {p['topic']}  {p['video_path']}")


def cmd_review(args) -> None:
    """Helpers for the GitHub-issue review flow (used by the workflows)."""
    if args.action == "issue":
        cfg = _cfg(args)
        platforms = sorted(make_publishers(cfg, open_store(cfg)))
        out = review.build_from_dir(Path(args.target), video_url=args.video_url, run_url=args.run_url, platforms=platforms)
        if not platforms:
            out["body"] += ("\n\n> ⚠️ No platform credentials are set yet (TikTok / Instagram / YouTube), so an approval "
                            "is recorded but cannot post until they are added. See README → Go live.")
        print(json.dumps(out))
    elif args.action == "post-id":
        pid = review.parse_post_id(Path(args.target).read_text())
        if not pid:
            raise SystemExit("no post id marker in that issue")
        print(pid)
    else:  # decide
        print(review.decision(Path(args.target).read_text()) or "none")


def cmd_hooks(args) -> None:
    store = open_store(_cfg(args))
    for h in store.hooks(limit=args.n):
        print(f"[{h.id}] {h.views:>12,}  {h.platform:9s} {h.hook_type:16s} {h.template}")


def cmd_metrics(args) -> None:
    cfg = _cfg(args)
    store = open_store(cfg)
    out = growth.collect(cfg, store, make_publishers(cfg, store))
    kit = growth.check_milestone(cfg, store, Path(cfg["output_dir"]))
    print(json.dumps({**out, "media_kit": str(kit) if kit else None}, indent=2))


def cmd_mediakit(args) -> None:
    cfg = _cfg(args)
    print(growth.write_media_kit(cfg, open_store(cfg), Path(cfg["output_dir"])))


def cmd_auth(args) -> None:
    cfg = _cfg(args)
    if args.platform == "tiktok":
        auth.tiktok(open_store(cfg), cfg["publish"]["platforms"]["tiktok"].get("handle") or cfg.get("handle", ""))
    elif args.platform == "youtube":
        auth.youtube(open_store(cfg))
    else:
        auth.instagram()


def cmd_doctor(args) -> None:
    cfg = _cfg(args)
    store = open_store(cfg)
    ok = lambda b: "ok " if b else "-- "  # noqa: E731
    print("tools")
    for b in ("ffmpeg", "ffprobe"):
        print(f"  {ok(shutil.which(b))}{b}")
    print("brain / research")
    sub = bool(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
    api = bool(os.environ.get("ANTHROPIC_API_KEY"))
    backend = cfg["llm"].get("backend", "auto")
    brain = "Claude API" if backend == "api" or (backend == "auto" and api) else "Claude Code CLI / your subscription"
    print(f"  brain: {brain}  (claude CLI {'found' if shutil.which('claude') else 'NOT found'}; "
          f"subscription token {'set' if sub else 'not set'}; API key {'set' if api else 'not set'})")
    for k, why in [("HOOKLOOP_STATE_KEY", "encrypts rotated tokens in state DB"), ("APIFY_TOKEN", "TikTok + Instagram hashtag research"),
                   ("YOUTUBE_API_KEY", "YouTube Shorts research"), ("OPENAI_API_KEY", "transcribing source hooks / openai TTS")]:
        print(f"  {ok(os.environ.get(k))}{k:20s} {why}")
    print(f"voice: {cfg['tts']['provider']}")
    print("publishers")
    for name, cls in REGISTRY.items():
        c = cfg["publish"]["platforms"].get(name, {})
        p = cls(cfg, store)
        state = "disabled" if not c.get("enabled") else ("ready" if p.configured() else "missing credentials")
        print(f"  {ok(state == 'ready')}{name:10s} {state}")
    print(f"publish mode: {cfg['publish']['mode']}")


def cmd_keygen(args) -> None:
    from cryptography.fernet import Fernet

    print(Fernet.generate_key().decode())


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="hookloop", description="Daily short-form content agent")
    ap.add_argument("-c", "--config", default="config.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="full daily loop: topic -> research -> hooks -> script -> render -> publish")
    p.add_argument("--dry-run", action="store_true", help="do everything except publish")
    p.add_argument("--offline", action="store_true", help="use bundled demo fixtures instead of live APIs")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("demo", help="offline end-to-end demo (no API keys), renders a real video")
    p.add_argument("--state"); p.add_argument("--out"); p.add_argument("--handle")
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("render", help="render a script.json to video")
    p.add_argument("script"); p.add_argument("-o", "--out", default="output/manual")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("approve", help="publish a post that is pending review (or retry failed platforms)")
    p.add_argument("post_id"); p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_approve)

    sub.add_parser("pending", help="list posts waiting for review").set_defaults(fn=cmd_pending)
    p = sub.add_parser("review", help="GitHub-issue review helpers: issue <post_dir> | post-id <body_file> | decide <comment_file>")
    p.add_argument("action", choices=["issue", "post-id", "decide"]); p.add_argument("target")
    p.add_argument("--video-url", default=""); p.add_argument("--run-url", default="")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("hooks", help="show the hook library"); p.add_argument("-n", type=int, default=25)
    p.set_defaults(fn=cmd_hooks)
    sub.add_parser("metrics", help="pull followers + post stats, check the 10k milestone").set_defaults(fn=cmd_metrics)
    sub.add_parser("mediakit", help="write a sponsorship media kit from current stats").set_defaults(fn=cmd_mediakit)
    p = sub.add_parser("auth", help="mint OAuth refresh tokens"); p.add_argument("platform", choices=["tiktok", "youtube", "instagram"])
    p.set_defaults(fn=cmd_auth)
    sub.add_parser("doctor", help="check tools and credentials").set_defaults(fn=cmd_doctor)
    sub.add_parser("keygen", help="generate HOOKLOOP_STATE_KEY").set_defaults(fn=cmd_keygen)

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("phonemizer").setLevel(logging.ERROR)
    args.fn(args)


if __name__ == "__main__":
    main()
