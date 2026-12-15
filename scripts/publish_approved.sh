#!/usr/bin/env bash
# Publish approved posts. Arg: a post id, or "issues" = every open review issue labelled `approve`.
# For each: restore the rendered video from its artifact, run `hookloop approve`, then report on the issue
# (close it on success; on failure swap `approve` for `publish-failed` so it is not retried in a loop).
# needs: GH_TOKEN, GITHUB_REPOSITORY; hookloop installed; publisher secrets in env
set -uo pipefail
ARG="${1:?post id or 'issues'}"
R="repos/$GITHUB_REPOSITORY"
RUN_URL="${GITHUB_SERVER_URL:-https://github.com}/$GITHUB_REPOSITORY/actions/runs/${GITHUB_RUN_ID:-0}"

declare -A ISSUE=()
if [ "$ARG" = "issues" ]; then
  while IFS=$'\t' read -r num body_b64; do
    [ -n "$num" ] || continue
    pid="$(echo "$body_b64" | base64 -d | grep -oE 'hookloop-post-id: [a-z0-9-]+' | head -1 | cut -d' ' -f2)"
    [ -n "$pid" ] && ISSUE["$pid"]="$num"
  done < <(gh api "$R/issues?labels=hookloop-review,approve&state=open&per_page=100" --jq '.[] | [.number, (.body|@base64)] | @tsv')
  IDS=("${!ISSUE[@]}")
else
  IDS=("$ARG")
  num="$(gh api "$R/issues?labels=hookloop-review&state=open&per_page=100" --jq ".[] | select(.body | contains(\"hookloop-post-id: $ARG -->\")) | .number" | head -1)"
  [ -n "$num" ] && ISSUE["$ARG"]="$num"
fi
[ "${#IDS[@]}" -gt 0 ] || { echo "nothing approved to publish"; exit 0; }

comment() { [ -n "${ISSUE[$1]:-}" ] && gh api "$R/issues/${ISSUE[$1]}/comments" -f body="$2" >/dev/null; return 0; }
rc=0
for PID in "${IDS[@]}"; do
  echo "::group::publish $PID"
  if ! [[ "$PID" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9-]+$ ]]; then echo "::error::'$PID' is not a post id"; rc=1; echo "::endgroup::"; continue; fi
  out=""; ok=1
  AID="$(gh api "$R/actions/artifacts?name=hookloop-$PID" --jq '.artifacts[0].id // empty')"
  if [ -z "$AID" ]; then
    out="no rendered video found for $PID (artifacts expire after 30 days)"; ok=0
  else
    rm -rf /tmp/post /tmp/post.zip && mkdir -p /tmp/post "output/$PID"
    gh api "$R/actions/artifacts/$AID/zip" > /tmp/post.zip && unzip -o -q /tmp/post.zip -d /tmp/post
    find /tmp/post \( -name 'video*.mp4' -o -name 'cover*.jpg' \) -exec cp {} "output/$PID/" \;
    if [ ! -f "output/$PID/video.mp4" ]; then out="artifact has no video.mp4"; ok=0
    else out="$(hookloop -c config.yaml approve "$PID" 2>&1)" || ok=0; fi
  fi
  echo "$out"
  if [ "$ok" = 1 ]; then
    comment "$PID" "$(printf 'Published by [this run](%s):\n```\n%s\n```' "$RUN_URL" "$(echo "$out" | tail -20)")"
    [ -n "${ISSUE[$PID]:-}" ] && gh api -X PATCH "$R/issues/${ISSUE[$PID]}" -f state=closed -f state_reason=completed >/dev/null
  else
    rc=1
    echo "::error::$PID: $(echo "$out" | tail -1)"
    comment "$PID" "$(printf 'Approved, but publishing failed in [this run](%s). The post is still pending; re-add the `approve` label (or comment `/approve`) to retry.\n```\n%s\n```' "$RUN_URL" "$(echo "$out" | tail -20)")"
    if [ -n "${ISSUE[$PID]:-}" ]; then
      gh api -X DELETE "$R/issues/${ISSUE[$PID]}/labels/approve" >/dev/null 2>&1 || true
      gh api "$R/issues/${ISSUE[$PID]}/labels" -f 'labels[]=publish-failed' >/dev/null || true
    fi
  fi
  echo "::endgroup::"
done
exit $rc
