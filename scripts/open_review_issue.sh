#!/usr/bin/env bash
# Open one review issue for a rendered post (idempotent: skips if an issue for it already exists).
# usage: open_review_issue.sh <output/post_id dir> <video_url> <run_url>
# needs: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_REPOSITORY_OWNER; hookloop installed
set -euo pipefail
DIR="$1"; VIDEO_URL="${2:-}"; RUN_URL="${3:-}"
PID="$(basename "$DIR")"
[[ "$PID" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9-]+$ ]] || { echo "::error::'$PID' is not a post id"; exit 1; }
R="repos/$GITHUB_REPOSITORY"

ensure_label() { gh api "$R/labels/$1" >/dev/null 2>&1 || gh api "$R/labels" -f name="$1" -f color="$2" -f description="$3" >/dev/null || true; }
ensure_label hookloop-review 1d76db "hookloop video waiting for your review"
ensure_label approve 0e8a16 "hookloop: publish this video"
ensure_label reject b60205 "hookloop: do not publish this video"
ensure_label publish-failed e99695 "hookloop: approved but publishing failed"

# any issue (open or closed) already carrying this post id?
if gh api "$R/issues?labels=hookloop-review&state=all&per_page=100" --jq '.[].body' | grep -qF "hookloop-post-id: $PID -->"; then
  echo "review issue for $PID already exists; skipping"; exit 0
fi

json="$(hookloop -c config.yaml review issue "$DIR" --video-url "$VIDEO_URL" --run-url "$RUN_URL")"
url="$(jq -n --argjson j "$json" --arg owner "$GITHUB_REPOSITORY_OWNER" \
  '{title: $j.title, body: $j.body, labels: ["hookloop-review"], assignees: [$owner]}' \
  | gh api "$R/issues" --input - --jq .html_url)"
echo "opened review issue: $url"
[ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "**Review issue:** $url" >> "$GITHUB_STEP_SUMMARY" || true
