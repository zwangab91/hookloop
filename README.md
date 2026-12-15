# hookloop

A daily agent that runs the "AI content creator" playbook end to end: it finds what's hot,
studies the openings of 1M+ view videos, writes an original ≤45-second script on a proven hook,
renders a vertical video, and publishes it to TikTok, Instagram Reels and YouTube Shorts. Then it
learns from its own results.

```
 ┌─ 1 topic ──► 2 hashtag search ──► 3 keep 1M+ ──► 4 study first 10s ─┐
 │  (rotates     TikTok · IG · YT      views          → hook library     │
 │   daily)                                                              ▼
 7 growth ◄── 6 publish daily ◄────── 5 write ≤45s script ─► render MP4
 (bandit over   TikTok · Reels ·        (critic loop,         (TTS, karaoke
  hook types,   Shorts · webhook         originality guard)    captions)
  10k alert)
```

## The playbook → code

| # | Playbook step | What the agent does | Code |
|---|---|---|---|
| 1 | Pick a hot topic | **Trend-first:** scans the area's broad hashtags for videos posted in the last 14 days with 1M+ views, has Claude group them into themes, and picks the strongest one not used in the last 7 days (plus sourced facts). With no view data it falls back to Claude web-searching what's hot in the area | `steps/topic.py` |
| 2 | Search the topic's hashtag | TikTok + Instagram via Apify scrapers, YouTube Shorts via Data API | `steps/research.py`, `providers/sources.py` |
| 3 | Watch videos with 1M+ views | Filters by views (default 1,000,000), recency, ≤90s; falls back to top-N if nothing clears the bar | `steps/research.py` |
| 4 | Copy the first 10 seconds | Downloads only the first 10s, transcribes it, grabs 4 frames, and Claude (vision) abstracts the hook into a reusable template + beat structure | `steps/hooks.py` |
| 5 | Keep it ≤45 seconds | Word budget, then real duration check after TTS (speed up ≤1.2× or drop a beat) | `steps/script.py`, `steps/render.py` |
| 6 | Post daily, rotate topic | Daily GitHub Actions cron; a topic can't repeat inside `rotation_days`; publishes to every configured surface | `steps/publish.py`, `.github/workflows/daily.yml` |
| 7 | Monetize at 10k | Pulls followers + views, Thompson-samples which hook types beat your median, writes `media_kit.md` and pings you when you cross 10k | `steps/growth.py` |

"Copy the first 10 seconds" is implemented as copying the **structure** (hook type, beats,
pacing, on-screen pattern), never the creator's words: templates are abstracted, and a trigram
overlap guard blocks any script that's too close to a source opening.

## Try it now (no API keys)

```bash
pip install -e ".[kokoro]"       # needs ffmpeg on PATH
hookloop demo --handle @you       # runs the whole loop on bundled fixtures, renders a real video
open demo_output/*/video.mp4
```

The demo uses synthetic research rows and a canned script, a free local voice (Kokoro), and
publishing in dry-run mode. Everything else is the production code path.

## Go live

1. `cp config.example.yaml config.yaml` and set `niche` (the area, e.g. "AI tools and AI engineering"), `handle`, and the scan hashtags / fallback topic pool.
2. Connect Claude, using **your Claude subscription** (no API billing):
   ```bash
   npm install -g @anthropic-ai/claude-code   # if you don't have Claude Code yet
   claude setup-token                          # opens a browser, prints sk-ant-oat01-...
   gh secret set CLAUDE_CODE_OAUTH_TOKEN -R <you>/hookloop   # paste the token
   ```
   hookloop then calls Claude through the official CLI (`claude -p --json-schema`). Anthropic only
   allows subscription logins through its own apps, so the agent never uses the token directly.
   Subscription usage from `claude -p` draws on your plan's monthly Agent SDK credit, not your chat limits.
   Prefer pay-per-token? Set `ANTHROPIC_API_KEY` instead (it wins if both are set; `llm.backend` forces one).
   Get the other keys in `.env.example`. Run `hookloop doctor` to see what's missing.
3. Mint platform tokens once: `hookloop auth tiktok`, `hookloop auth youtube`, `hookloop auth instagram`.
4. `hookloop keygen` → `HOOKLOOP_STATE_KEY` (encrypts rotated OAuth tokens in the committed state DB).
5. `hookloop run --dry-run` locally, watch `output/<date>-<topic>/video.mp4`.
6. Push to a **private** GitHub repo, add the env vars as Actions secrets, and the workflow runs daily.

Want to see each video before it goes out? Set `publish.mode: review` (the default in `config.yaml`).
The run renders, pings Slack if `SLACK_WEBHOOK_URL` is set, opens a review issue, and waits.

### Review from your phone (GitHub issues)

Each review-mode run opens **one GitHub issue** labelled `hookloop-review`, assigned to the repo owner, so
it shows up in the GitHub mobile app's notifications. The issue has:

- a **Watch the video** link: the MP4 is uploaded as an unzipped artifact, so it opens directly (sign-in required, kept 30 days);
- the hook, topic and why it was picked, the caption and hashtags, the full script, and which platforms an approval publishes to.

To decide, reply on the issue (only the repo owner's replies count):

| You do | What happens |
|---|---|
| comment `/approve` (also `approve`, `ship it`, `lgtm`, 👍) or add the `approve` label | `.github/workflows/review.yml` dispatches **hookloop daily** with `approve: issues`, which publishes every open review issue labelled `approve`, comments the result, and closes the issue |
| comment `/reject` (also `skip`, 👎), add the `reject` label, or close the issue | nothing is posted; the issue is closed |
| publishing fails (e.g. no platform credentials yet) | the issue gets the error as a comment, `approve` is swapped for `publish-failed`, and the post stays `pending_review`; approve again to retry |

This is still review mode: nothing posts without your approval. The old routes still work:
`hookloop approve <post_id>` locally, or Actions → hookloop daily → Run workflow → `approve: <post_id>`.

Posts that were already pending before this flow existed can get issues too: Actions → hookloop review →
Run workflow → `backfill: N` opens issues for the N newest pending posts whose video has not expired.

## Status (2026-12-15)

- The daily workflow runs green every day in review mode, with the Claude subscription token as the brain.
- **Nothing has been published yet.** 24 videos are `pending_review` (2026-11-20 → 2026-12-15).
- **No publishing credentials are set.** The run log shows `TIKTOK_*`, `IG_*` and `YT_*` secrets all empty and no tokens
  in `state/hookloop.db`, so an approval cannot post anywhere until at least one platform is connected
  (`hookloop auth youtube` etc., see *Go live* steps 3 and 6). Approving now leaves a `publish-failed` note and keeps the post pending.
- **Research keys are missing**, so the trend-first path never runs (see below).
- `SLACK_WEBHOOK_URL` is not set, so the review issue is now the only notification.

### Missing research keys and what each unlocks

| Secret | Unlocks | Without it (today) |
|---|---|---|
| `APIFY_TOKEN` | Steps 2–4 on TikTok + Instagram: hashtag search for 1M+ view videos, the trend scan that picks topics from what is actually going viral, and the hook library learned from their first 10 seconds | 0 source videos and an empty hook library; topics come from Claude web search; scripts use generic hook types |
| `YOUTUBE_API_KEY` | The same research and trend scan on YouTube Shorts (YouTube Data API v3, free quota) | YouTube Shorts are not studied |
| `OPENAI_API_KEY` | Transcribing the first 10s of each source video (or set `research.transcriber: local` and install `.[local-asr]` to do it for free) | hooks are learned from frames + captions only, once research keys exist |

Each needs an account with that provider (Apify has a free tier with monthly credit; the YouTube key is free on a Google Cloud project).
Add them as Actions secrets; `hookloop doctor` shows what is set.

### Next steps

1. Owner: connect at least one platform (YouTube Shorts is the cheapest: `hookloop auth youtube`, then add `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` as secrets).
2. Owner: review the open `hookloop-review` issues and approve or reject.
3. Owner (optional): add `YOUTUBE_API_KEY` and `APIFY_TOKEN` to turn on trend-first topics and the hook library.

## Platform rules to know (checked Nov 2026)

| Surface | Fully automatic on day 1? | Notes |
|---|---|---|
| Instagram Reels | **Yes** | Professional account + your own Meta app in dev mode with you as tester. Resumable upload, so there's no public video URL to host. |
| TikTok | Private only until audit | Unaudited Direct Post apps can only post `SELF_ONLY`. hookloop detects this, posts private, and warns. `method: inbox` sends each video to your TikTok drafts instead, so posting takes one tap. Apply for the Direct Post audit to go fully automatic. |
| YouTube Shorts | Private only until audit | Uploads from unaudited Google Cloud projects are locked private. Submit the YouTube API Services audit form. `containsSyntheticMedia` is set to disclose the AI voice. |
| Anything else | via webhook | `publish.platforms.webhook` POSTs the MP4 + caption to n8n/Make, which can fan out to X, LinkedIn, Threads, etc. |

Label AI-generated content where a platform requires it. On TikTok, add the AIGC flag through
`publish.platforms.tiktok.post_info_extra`, following TikTok's current field name.

## Make it yours

- **Your voice**: `tts.provider: elevenlabs` with a clone of your voice (`voice_id`). `openai` (gpt-4o-mini-tts) is another option.
- **Look**: `render.theme` colors, `render.fonts`, optional `render.music` loop (use royalty-free audio).
- **Brain**: `llm.model` / `llm.fast_model`; the critic runs on the fast model.
- **Scrapers**: Apify actor IDs and inputs live in config, so if an actor changes you can swap it without touching code.

## Commands

```
hookloop run [--dry-run] [--offline]   full daily loop
hookloop demo                          offline end-to-end demo
hookloop approve <post_id>             publish a reviewed post / retry failed platforms
hookloop pending                       posts waiting for review
hookloop review issue|post-id|decide …   helpers the review-issue workflows use
hookloop hooks                         the hook library (what 1M+ videos taught it)
hookloop metrics                       followers + post stats, 10k milestone check
hookloop mediakit                      sponsorship one-pager from current stats
hookloop render script.json -o dir     render any script
hookloop auth tiktok|youtube|instagram mint OAuth tokens
hookloop doctor | keygen
```

## Tests

`pip install -e ".[dev]" && pytest`. The suite also covers the review-issue text, `/approve` parsing,
and that approving without credentials keeps a post pending. They cover topic rotation, the 1M filter,
script rules and the originality guard, the critic revision, the hook bandit, the milestone,
token encryption, the Claude tool-loop (web search pause/resume), and each publisher's request
flow against mocked APIs, including TikTok's unaudited fallback, Instagram's resumable upload,
and YouTube's resumable upload with the private-lock warning.
