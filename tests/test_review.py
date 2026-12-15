"""The GitHub-issue review flow: issue text, approval parsing, and approve without credentials."""
import argparse
import json

import pytest

from hookloop import cli, review
from hookloop.config import load_config
from hookloop.pipeline import open_store

PID = "2026-12-15-gpt-6-3-astra-launch"
SUMMARY = {"post_id": PID, "topic": "GPT-6.3 Astra launch", "duration": 36.9, "hook": "Stop picking AI models by benchmark score alone.",
           "hook_type": "mistake_callout", "topic_method": "web_search", "topic_why": "launched this week",
           "trend_examples": [{"url": "https://example.com/v", "views": 1200000}]}
SCRIPT = {"title": "t", "caption": "Pick models by cost per solved task.", "hashtags": ["ai", "gpt6"],
          "segments": [{"style": "hook", "voiceover": "Stop picking AI models by benchmark score alone."},
                       {"style": "cta", "voiceover": "Follow for one practical AI tip a day."}]}


@pytest.fixture
def cfg(tmp_path):
    c = load_config()
    c["state_dir"] = str(tmp_path)
    return c


def test_issue_body_has_marker_video_script_and_instructions():
    body = review.issue_body(SUMMARY, SCRIPT, video_url="https://github.com/o/r/actions/runs/1/artifacts/2",
                             run_url="https://github.com/o/r/actions/runs/1", platforms=["youtube"])
    assert review.parse_post_id(body) == PID
    assert "[Watch the video](https://github.com/o/r/actions/runs/1/artifacts/2)" in body
    assert "Stop picking AI models" in body and "#gpt6" in body and "Full script" in body
    assert "`/approve`" in body and "`/reject`" in body and "Publishes to: youtube" in body
    assert "[1,200,000](https://example.com/v)" in body
    assert review.issue_title(SUMMARY) == f"Review: GPT-6.3 Astra launch (36.9s) · {PID}"


def test_parse_post_id_rejects_missing_or_malformed_markers():
    assert review.parse_post_id("no marker here") is None
    assert review.parse_post_id("<!-- hookloop-post-id: ../../etc -->") is None
    assert review.parse_post_id(f"text\n<!--hookloop-post-id:{PID}-->") == PID


@pytest.mark.parametrize("text,want", [
    ("/approve", "approve"), ("Approve!", "approve"), ("ship it", "approve"), ("👍", "approve"), ("LGTM\nnice one", "approve"),
    ("/reject", "reject"), ("skip.", "reject"),
    ("approve this after you fix the caption", None), ("", None), ("looks good but change the hook", None),
])
def test_decision_only_counts_short_explicit_replies(text, want):
    assert review.decision(text) == want


def test_cli_review_issue_from_run_dir_warns_without_credentials(cfg, tmp_path, monkeypatch, capsys):
    d = tmp_path / "output" / PID
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps(SUMMARY))
    (d / "script.json").write_text(json.dumps(SCRIPT))
    cfg.update(state_dir=str(tmp_path / "state"), output_dir=str(tmp_path / "output"))
    monkeypatch.setattr(cli, "_cfg", lambda a: cfg)
    for k in ("TIKTOK_CLIENT_KEY", "IG_USER_ID", "YT_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    cli.cmd_review(argparse.Namespace(action="issue", target=str(d), video_url="https://v", run_url=""))
    out = json.loads(capsys.readouterr().out)
    assert out["title"].startswith("Review: GPT-6.3 Astra launch")
    assert review.parse_post_id(out["body"]) == PID
    assert "No platform credentials are set yet" in out["body"]


def test_cli_review_decide_and_post_id(tmp_path, capsys):
    f = tmp_path / "c.txt"
    f.write_text("/approve")
    cli.cmd_review(argparse.Namespace(action="decide", target=str(f), video_url="", run_url=""))
    f.write_text(review.issue_body(SUMMARY, SCRIPT))
    cli.cmd_review(argparse.Namespace(action="post-id", target=str(f), video_url="", run_url=""))
    assert capsys.readouterr().out.split() == ["approve", PID]


def test_approve_without_any_credentials_keeps_post_pending(cfg, tmp_path, monkeypatch):
    cfg.update(state_dir=str(tmp_path / "state"), output_dir=str(tmp_path / "output"), handle="@realhandle")
    store = open_store(cfg)
    store.create_post(PID, "t", None, "x", SCRIPT, str(tmp_path / "output" / PID / "video.mp4"), "pending_review")
    monkeypatch.setattr(cli, "_cfg", lambda a: cfg)
    monkeypatch.setattr(cli, "make_publishers", lambda c, s: {})
    with pytest.raises(SystemExit, match="no platform has credentials"):
        cli.cmd_approve(argparse.Namespace(post_id=PID, dry_run=False))
    assert open_store(cfg).get_post(PID)["status"] == "pending_review"
