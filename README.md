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
| Upload | Chunked and resumable: after a dropped connection the phone asks how much arrived and carries on. Same protocol as Cloud Storage resumable uploads. |
| Variant builder | Balanced combination picker (six by default for the light format, up to 12), recipes stored per variant, FFmpeg render to Instagram's spec with the hook burned in one of three text styles (classic, label, shade), one-at-a-time review with hook and caption editing, approve-all. Caption-only copies are refused. |
| Publisher | Randomised schedule at matched times across days, container created just before publish, status polling, live quota check, retries. |
| Collector | Snapshots at 24 hours, 72 hours and 7 days, comment pulls. |
| Verdict engine | Lead metric by goal, baseline from the creator's history, re-roll spread, winner, keep testing and pivot rules, confidence, element effects, fatigue, boost candidates. Verdicts wait for a reviewer before the creator sees them. See "How verdicts are calibrated" below. |
| Audience detection | Comments across recent reels are grouped by who is speaking. A group seen on two or more reels supports a matching hypothesis or becomes a new possible audience. Comments alone never confirm an audience; that takes a winning test. |
| Playbook | Releasing a verdict records what worked, what stayed flat and what is spent. A winner switches the creator to stretch mode, and the next brief on that concept keeps the winning hook as a control and varies it one thing at a time. Fatigue or a pivot returns them to explore mode. |
| Try this today | One recommendation at the top of Home, refreshed each morning at 05:00 UTC: which of the creator's own watched clips to reuse, five openings, the overlay style, a caption with [gaps] for personal details, and why (the evidence a tap away). A guided flow turns it into trial versions with no filming. Reels with licensed music are never offered as footage, because the model can't watch them. |
| AI model | Gemini over REST behind `ModelClient`: audience suggestions, briefs, captions, video tagging (the opening seconds are sampled at a higher frame rate), comment grouping and verdict wording. Every call is logged with its prompt version and token use. An offline stand-in is the default. |

Not built yet: the difference check on tagged variants and a review console UI (the API exists). Instagram tokens are encrypted with a key held in Secret Manager rather than Cloud KMS, which is simpler to run and can be swapped behind the same interface later.

## How verdicts are calibrated

The thresholds are no longer fixed guesses. Three rules set them:

- **Counting noise.** For shares or saves per reach, a variant's margin is measured against the larger of the creator's normal spread and the noise that comes from counting alone at that variant's reach. At 1% shares and 300 reach that noise is as large as the rate itself, so a low-reach fluke cannot win.
- **False-winner rate.** The margin a result must clear is set so that a test where nothing truly differs produces a "winner" about 10% of the time (`false_winner_rate`), however many variants and elements are compared. It widens when the spread was estimated from few posts.
- **Confidence** uses the same scale: medium at a 5% rate, high at 1% with enough reach.

Check them with:

```bash
cd backend
PYTHONPATH=. uv run python -m app.cli simulate --variants 6 --reach 1000    # luck versus real lifts
PYTHONPATH=. uv run python -m app.cli backtest <creator-id>                 # replay a creator's history
```

`simulate` shows the trade-off plainly: with six variants at 1,000 reach each, the rules crown a false winner in about 5% of tests, find a variant that is truly three times better about three times in four, and find one that is twice as good only about a quarter of the time. Small accounts will often hear "keep testing" unless a variant is much better. `backtest` replays the rules over real history, scoring each reel only against what came before it, and sweeps the thresholds; it is the tool for the back-test on a real account. Override thresholds with `CTP_VERDICT_THRESHOLDS`.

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
PYTHONPATH=. uv run python -m app.cli migrate   # app tables, plus the job queue's the first time

# terminal 1: API
uv run uvicorn app.main:app --reload --port 8000
# terminal 2: worker (publishing, collection, ingest, renders)
PYTHONPATH=. uv run procrastinate --app=app.worker.app.app worker
# terminal 3: web app with hot reload on http://localhost:5173
cd ../web && npm install && npm run dev
```

Sign in with any email: with no mail server configured, the "check your email" screen shows the sign-in link itself. With `CTP_INSTAGRAM_MODE=fake`, "Continue with Instagram" connects a stand-in account with twelve old reels and some sample comments, so the audit, audiences, briefs, uploads, renders and scheduling can all be clicked through.

To use Gemini instead of the offline stand-in, set `CTP_MODEL_MODE=live` and `CTP_GEMINI_API_KEY` in `backend/.env`. That file is gitignored; never commit the key.

## Sign-in

- **Creators** sign in with a single-use emailed link (15 minutes, stored only as a hash) or with Instagram. Either way the browser holds a signed, HttpOnly, SameSite=Lax session cookie; there are no passwords. Writes from another site are refused.
- **Instagram as sign-in.** The first Meta login creates the creator (when sign-up is open) and later logins find them by Instagram account. The login state is signed and tied to the browser by a cookie, so nothing is kept in server memory.
- **Pilot list.** With `CTP_SIGNUP=invite`, only emails a reviewer has invited can sign in: `POST /api/review/invites {"email": ...}`. The sign-in form answers the same either way, so it cannot be used to find out who is on the list.
- **Reviewers** are people whose email is in `CTP_REVIEWER_EMAILS`. They sign in like anyone else and can then use the `/api/review/...` routes. `CTP_ADMIN_TOKEN` is an optional extra for scripts.
- **Meta's callbacks.** `POST /auth/meta/data-deletion` and `POST /auth/meta/deauthorize` verify Meta's signed request with the app secret. Deletion removes the creator, everything they own and their media, and returns the confirmation page Meta asks for (`/deletion?code=...`).
- Outside production, tests and scripts can still act as a creator with an `X-Creator-Id` header. In production that header is ignored.

## Hosting on Google Cloud

Two Cloud Run services from one image, Cloud SQL for Postgres, a private Cloud Storage bucket and Secret Manager. Region `europe-west2` (London) unless you change it.

```bash
gcloud auth login
cp deploy/config.env.example deploy/config.env    # project id, reviewer emails, mail settings
./deploy/setup.sh     # once: database, bucket, service identities, secrets
./deploy/deploy.sh    # every release: build, migrate, roll out
```

- **Secrets** live only in Secret Manager: the database URL, the token encryption key, the session secret, the Gemini key, the SMTP password and the Meta app secret. `setup.sh` generates the first three and asks for the rest at a hidden prompt, so no secret is ever in a file, a command line or the repository. Change one later with `./deploy/set-secret.sh <name>`.
- **Web** (`ctp-web`) is public and scales to zero.
- **Worker** (`ctp-worker`) is private and also scales to zero. Instead of a process that runs forever, it is an HTTP service that drains the job queue when called (`app/worker/http.py`): Cloud Scheduler calls it every minute for publishing and collection, and the web app calls it the moment it queues a render or an ingest. Jobs interrupted by an instance stopping are put back in the queue.
- **Media** never passes through the web app. The phone uploads straight to the bucket over a resumable upload link, and previews, FFmpeg and Instagram's fetch at publish time all use short-lived signed links. The services sign those as themselves, so there is no key file.
- **Database** is the one always-on cost (the smallest Cloud SQL instance). Migrations run as a Cloud Run job on every deploy.
- The app refuses to start in production with development defaults (weak session secret, no token key, no real mail, non-https address).

Instagram stays on the stand-in until the Meta app exists; hosted, the stand-in cannot be used to sign in, only to connect a pretend account after an email sign-in. To go live: set `META_APP_ID` and `INSTAGRAM_MODE=live` in `deploy/config.env`, run `./deploy/set-secret.sh ctp-meta-app-secret`, and deploy. `deploy.sh` prints the three addresses the Meta app settings need.

The deploy scripts and the Cloud Storage code path have not yet been run against a real project; expect small fixes on the first deploy.

## Tests

```bash
docker compose exec db createdb -U postgres ctp_test
cd backend
CTP_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5432/ctp_test uv run pytest
```

The suite runs the real migrations, the verdict rules and their calibration, the combination picker, FFmpeg renders, every publishing failure path, the collector, resumable uploads, sign-in and sessions, Meta's callbacks, audience detection, the playbook and stretch loop, and the whole flow through the HTTP API. It uses the offline model stand-in, so it needs no key.

## Layout

```
backend/app/
  models.py                 data model
  domain/                   pure logic: verdict engine, back-test, combination picker, schedule, recipe, tags, FFmpeg render
  integrations/             Instagram (live and stand-in), model client and Gemini, token encryption, media storage (disk or Cloud Storage), mail
  services/                 accounts and ingest, builder, publisher, collector, verdicts, audience, playbook, backtest
  cli.py                    migrate, simulate and backtest commands
  worker/                   Postgres-backed job queue (Procrastinate), periodic jobs, and the wake-on-call service for Cloud Run
  api/auth.py               sign-in, sessions, Meta login and Meta's callbacks
  api/routes.py             HTTP API for the web app and the review console
backend/migrations/         Alembic
web/                        React, Vite and Tailwind phone web app, served by the backend in production
deploy/                     Google Cloud setup and deploy scripts
Dockerfile                  one image for the Cloud Run web and worker services
```
