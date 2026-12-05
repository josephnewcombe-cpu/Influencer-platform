# Creator testing platform

Version one of a testing coach for nano and micro creators on Instagram. It tells a creator what to film, turns one shoot into several distinct variants, publishes them as trial reels, reads the results and gives a verdict: winner, keep testing, or pivot.

This repository holds one Python backend (web API and background worker from the same code) and a phone-first web app. Instagram and the AI model sit behind interfaces with offline stand-ins, so the whole loop runs locally today without Meta or Gemini credentials.

## What works now

| Part | State |
| --- | --- |
| Data model and migrations | All tables from the build plan, plus `alert`. Postgres, Alembic. |
| Onboarding | Viewer and feeling, AI-suggested audiences, up to three hypotheses. |
| Connect Instagram | Login flow, encrypted token storage, refresh ahead of expiry, disconnect and full data deletion. Runs on the stand-in. |
| Audit | Back-catalogue ingest (last 50 reels), metrics, comments without usernames, tags; a first audit screen. |
| Brief | Light format (one clip, several hooks) and full format (openers, core, endings, cutaways), written through the model interface. |
| Upload | Per-slot phone upload with progress; FFmpeg probe on arrival; re-shoot prompts for short, landscape or low-frame-rate clips. |
| Variant builder | Balanced combination picker (6 to 12), recipes stored per variant, FFmpeg render to Instagram's spec with the hook burned in, creator approval before anything schedules. Caption-only copies are refused. |
| Publisher | Randomised schedule at matched times across days, container created just before publish, status polling, live quota check, retries. |
| Collector | Snapshots at 24 hours, 72 hours and 7 days, comment pulls. |
| Verdict engine | Lead metric by goal, baseline from the creator's history, re-roll spread, winner, keep testing and pivot rules, confidence, element effects, fatigue, boost candidates. Verdicts wait for a reviewer before the creator sees them. |

Not built yet: the live Gemini client, the Cloud Storage and Cloud KMS adapters, audience detection from comment groups, the playbook feeding back into briefs, a review console UI (the API exists), real sign-in, and the deploy pipeline.

## Decisions taken from the API findings

- **Unified Login.** Instagram Login is closed to new apps, so the live client targets `graph.facebook.com` with the `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights` and `instagram_manage_comments` permissions.
- **Growth leads on shares per reach.** The API reports no follows per reel.
- **No silent fallback.** If Instagram refuses a trial reel (follower requirement or trial cap), the test pauses and the creator is alerted. They choose to wait or to post the rest as ordinary reels. Accounts under 200 followers get a warning when they schedule.
- **Non-follower readings.** Trial reels have no follower split in the API, so snapshots taken before the creator graduates a trial are marked `non_follower_only`.
- **Quota.** Plan for 50 posts a day and read `content_publishing_limit` before each publish.

The live Instagram client (`backend/app/integrations/instagram/graph.py`) is written from Meta's docs but has never run against a real app. Lines marked `VERIFY` need checking on the team's Meta app with a tester account first.

## Run it locally

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, FFmpeg and Docker (for Postgres).

```bash
docker compose up -d db
cd backend
cp .env.example .env          # then set CTP_TOKEN_ENCRYPTION_KEY (command in the file)
uv sync
uv run alembic upgrade head
PYTHONPATH=. uv run procrastinate --app=app.worker.app.app schema --apply

# terminal 1: API
uv run uvicorn app.main:app --reload --port 8000
# terminal 2: worker (publishing, collection, ingest, renders)
PYTHONPATH=. uv run procrastinate --app=app.worker.app.app worker
# terminal 3: web app with hot reload on http://localhost:5173
cd ../web && npm install && npm run dev
```

With `CTP_INSTAGRAM_MODE=fake`, "Continue with Instagram" connects a stand-in account with twelve old reels, so the audit, briefs, uploads, renders and scheduling can all be clicked through.

## Tests

```bash
docker compose exec db createdb -U postgres ctp_test
cd backend
CTP_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5432/ctp_test uv run pytest
```

The suite runs the real migration, the verdict rules, the combination picker, FFmpeg renders, every publishing failure path, the collector, and the whole loop through the HTTP API.

## Layout

```
backend/app/
  models.py                 data model
  domain/                   pure logic: verdict engine, combination picker, schedule, recipe, tags, FFmpeg render
  integrations/             Instagram (live and stand-in), model client, token encryption, media storage
  services/                 accounts and ingest, builder, publisher, collector, verdicts
  worker/                   Postgres-backed job queue (Procrastinate) and periodic jobs
  api/routes.py             HTTP API for the web app and the review console
backend/migrations/         Alembic
web/                        React, Vite and Tailwind phone web app, served by the backend in production
Dockerfile                  one image for the Cloud Run web and worker services
```
