# Shared by the deploy scripts. Source, don't run.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ ! -f deploy/config.env ]]; then
  echo "Copy deploy/config.env.example to deploy/config.env and fill it in first." >&2
  exit 1
fi
set -a
# shellcheck disable=SC1091
source deploy/config.env
set +a
: "${PROJECT_ID:?Set PROJECT_ID in deploy/config.env}"
REGION="${REGION:-europe-west2}"

export CLOUDSDK_CORE_PROJECT="$PROJECT_ID"
export CLOUDSDK_CORE_DISABLE_PROMPTS=1

SQL_INSTANCE=ctp-db
SQL_CONNECTION="$PROJECT_ID:$REGION:$SQL_INSTANCE"
BUCKET="$PROJECT_ID-ctp-media"
REPO=ctp
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/$REPO/app"
WEB_SA="ctp-web@$PROJECT_ID.iam.gserviceaccount.com"
WORKER_SA="ctp-worker@$PROJECT_ID.iam.gserviceaccount.com"
TICK_SA="ctp-scheduler@$PROJECT_ID.iam.gserviceaccount.com"

# Every secret the app reads, as ENV_VAR=secret-name.
SECRETS=(
  CTP_DATABASE_URL=ctp-database-url
  CTP_TOKEN_ENCRYPTION_KEY=ctp-token-key
  CTP_SESSION_SECRET=ctp-session-secret
  CTP_GEMINI_API_KEY=ctp-gemini-key
  CTP_SMTP_PASSWORD=ctp-smtp-password
  CTP_META_APP_SECRET=ctp-meta-app-secret
  CTP_GOOGLE_CLIENT_SECRET=ctp-google-client-secret
)

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

secret_exists() { gcloud secrets describe "$1" >/dev/null 2>&1; }

# put_secret NAME  (value on stdin, so it never appears in a command line or the shell history)
put_secret() {
  if ! secret_exists "$1"; then
    gcloud secrets create "$1" --replication-policy=automatic >/dev/null
  fi
  gcloud secrets versions add "$1" --data-file=- >/dev/null
}

# ask_secret NAME "question"  (hidden input; an empty answer stores a placeholder to fill in later)
ask_secret() {
  local value
  read -r -s -p "$2: " value </dev/tty
  echo
  printf '%s' "${value:-not-set}" | put_secret "$1"
}
