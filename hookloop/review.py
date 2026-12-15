"""Phone-friendly review: one GitHub issue per rendered video; a label or a comment approves it.

The workflows do the GitHub API calls; this module only builds the issue text and parses replies,
so it stays testable offline.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

LABEL = "hookloop-review"        # every review issue carries this
APPROVE_LABEL = "approve"        # add it (or comment /approve) to publish
REJECT_LABEL = "reject"          # add it (or comment /reject) to skip; nothing posts

MARKER = "hookloop-post-id"
_POST_ID = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9-]+$")
_MARKER_RE = re.compile(r"<!--\s*" + MARKER + r":\s*([a-z0-9-]+)\s*-->")

APPROVE_WORDS = {"/approve", "approve", "approved", "/ship", "ship", "ship it", "lgtm", "👍", "yes", "go"}
REJECT_WORDS = {"/reject", "reject", "rejected", "/skip", "skip", "no", "👎"}


def valid_post_id(post_id: str) -> bool:
    return bool(_POST_ID.match(post_id or ""))


def parse_post_id(issue_body: str) -> str | None:
    """The post id lives in a hidden marker so edits to the visible text can't change what gets published."""
    m = _MARKER_RE.search(issue_body or "")
    return m.group(1) if m and valid_post_id(m.group(1)) else None


def decision(comment: str) -> str | None:
    """'approve' | 'reject' | None for a review comment. Only a short, explicit reply counts."""
    first = (comment or "").strip().splitlines()[0].strip().lower().rstrip(".!") if (comment or "").strip() else ""
    if first in APPROVE_WORDS:
        return "approve"
    if first in REJECT_WORDS:
        return "reject"
    return None


def issue_title(summary: dict[str, Any]) -> str:
    return f"Review: {summary.get('topic', '?')} ({summary.get('duration', '?')}s) · {summary.get('post_id', '')}"


def issue_body(summary: dict[str, Any], script: dict[str, Any] | None = None, *, video_url: str = "",
               run_url: str = "", platforms: list[str] | None = None) -> str:
    pid = summary.get("post_id", "")
    script = script or {}
    lines = [f"<!-- {MARKER}: {pid} -->",
             f"### ▶️ [Watch the video]({video_url})" if video_url else "### ▶️ Video: see the run's artifacts",
             "",
             f"**Hook:** {summary.get('hook') or (script.get('segments') or [{}])[0].get('voiceover', '')}",
             f"**Topic:** {summary.get('topic', '')} · {summary.get('duration', '?')}s · hook type `{summary.get('hook_type', '')}`",
             ""]
    if summary.get("topic_why"):
        lines += [f"**Why this topic** ({summary.get('topic_method', '')}): {summary['topic_why']}", ""]
    if script.get("caption") or script.get("hashtags"):
        lines += [f"**Caption:** {script.get('caption', '')} " + " ".join("#" + h for h in script.get("hashtags", [])), ""]
    if script.get("segments"):
        lines += ["<details><summary>Full script</summary>", ""]
        lines += [f"{i + 1}. *({s.get('style')})* {s.get('voiceover')}" for i, s in enumerate(script["segments"])]
        lines += ["", "</details>", ""]
    if summary.get("trend_examples"):
        lines += ["1M+ videos behind it: " + ", ".join(f"[{e['views']:,}]({e['url']})" for e in summary["trend_examples"]), ""]
    lines += ["---",
              (f"**Approve:** comment `/approve` (or add the `{APPROVE_LABEL}` label). "
               f"Publishes to: {', '.join(platforms) if platforms else 'every enabled platform with credentials'}."),
              "**Skip:** comment `/reject` or just close this issue. Nothing is posted without your approval.",
              ""]
    if run_url:
        lines.append(f"<sub>Rendered by [this run]({run_url}). Post id `{pid}`. Videos expire 30 days after rendering.</sub>")
    return "\n".join(lines)


def build_from_dir(post_dir: Path, *, video_url: str = "", run_url: str = "",
                   platforms: list[str] | None = None) -> dict[str, str]:
    """Title + body from output/<post_id>/{summary,script}.json (what the daily run writes)."""
    summary = json.loads((post_dir / "summary.json").read_text()) if (post_dir / "summary.json").exists() else {}
    script = json.loads((post_dir / "script.json").read_text()) if (post_dir / "script.json").exists() else {}
    summary.setdefault("post_id", post_dir.name)
    summary.setdefault("topic", script.get("title", post_dir.name))
    return {"title": issue_title(summary),
            "body": issue_body(summary, script, video_url=video_url, run_url=run_url, platforms=platforms)}
