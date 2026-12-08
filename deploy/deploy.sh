#!/usr/bin/env bash
# Build the current code and put it live: migrate the database, then roll out the web app,
# the worker and the once-a-minute tick. Run setup.sh once before the first deploy.
source "$(dirname "$0")/lib.sh"

project_number="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
app_url="${APP_URL:-https://ctp-web-$project_number.$REGION.run.app}"
worker_url="https://ctp-worker-$project_number.$REGION.run.app"
tag="$IMAGE:$(git rev-parse --short HEAD 2>/dev/null || date +%s)"

say "Building $tag"
gcloud builds submit --tag "$tag" .

secrets_flag="$(IFS=,; echo "${SECRETS[*]/%/:latest}")"
env_file="$(mktemp)"
trap 'rm -f "$env_file"' EXIT
cat >"$env_file" <<YAML
CTP_ENV: "prod"
CTP_PUBLIC_BASE_URL: "$app_url"
CTP_WORKER_URL: "$worker_url"
CTP_STORAGE: "gcs"
CTP_GCS_BUCKET: "$BUCKET"
CTP_JOBS: "queue"
CTP_SIGNUP: "${SIGNUP:-invite}"
CTP_REVIEWER_EMAILS: "${REVIEWER_EMAILS:-}"
CTP_MAIL_MODE: "smtp"
CTP_MAIL_FROM: "${MAIL_FROM:-}"
CTP_SMTP_HOST: "${SMTP_HOST:-}"
CTP_SMTP_PORT: "${SMTP_PORT:-587}"
CTP_SMTP_USER: "${SMTP_USER:-}"
CTP_MODEL_MODE: "live"
CTP_INSTAGRAM_MODE: "${INSTAGRAM_MODE:-fake}"
CTP_META_APP_ID: "${META_APP_ID:-}"
CTP_META_LOGIN_CONFIG_ID: "${META_LOGIN_CONFIG_ID:-}"
CTP_GOOGLE_CLIENT_ID: "${GOOGLE_CLIENT_ID:-}"
CTP_META_REDIRECT_URI: "$app_url/auth/meta/callback"
YAML
common=(--image "$tag" --region "$REGION" --env-vars-file "$env_file" --set-secrets "$secrets_flag"
  --set-cloudsql-instances "$SQL_CONNECTION")

say "Updating the database"
gcloud run jobs deploy ctp-migrate "${common[@]}" --service-account "$WORKER_SA" \
  --command python --args=-m,app.cli,migrate --max-retries 0 --execute-now --wait

say "Worker (private, wakes when called, otherwise costs nothing)"
gcloud run deploy ctp-worker "${common[@]}" --service-account "$WORKER_SA" --no-allow-unauthenticated \
  --command uvicorn --args=app.worker.http:app,--host,0.0.0.0,--port,8080 \
  --cpu 2 --memory 2Gi --timeout 900 --concurrency 20 --min-instances 0 --max-instances 2
for sa in "$WEB_SA" "$TICK_SA"; do
  gcloud run services add-iam-policy-binding ctp-worker --region "$REGION" \
    --member="serviceAccount:$sa" --role=roles/run.invoker >/dev/null
done

say "Web app"
gcloud run deploy ctp-web "${common[@]}" --service-account "$WEB_SA" --allow-unauthenticated \
  --cpu 1 --memory 1Gi --timeout 300 --min-instances 0 --max-instances 4 --no-cpu-throttling
# --no-cpu-throttling: the web app wakes the worker from a background thread after it answers,
# which needs the CPU to stay on between requests. It still scales to zero when idle.

# The addresses above follow Cloud Run's naming rule. Check them against what it actually gave us.
real_worker="$(gcloud run services describe ctp-worker --region "$REGION" --format='value(status.url)')"
real_web="$(gcloud run services describe ctp-web --region "$REGION" --format='value(status.url)')"
if [[ "$real_worker" != "$worker_url" || ( -z "${APP_URL:-}" && "$real_web" != "$app_url" ) ]]; then
  say "Cloud Run gave different addresses than expected; pointing the app at them"
  worker_url="$real_worker"
  [[ -z "${APP_URL:-}" ]] && app_url="$real_web"
  for svc in ctp-worker ctp-web; do
    gcloud run services update "$svc" --region "$REGION" --update-env-vars \
      "CTP_PUBLIC_BASE_URL=$app_url,CTP_WORKER_URL=$worker_url,CTP_META_REDIRECT_URI=$app_url/auth/meta/callback"
  done
fi

say "Once-a-minute tick"
tick=(--location "$REGION" --schedule "* * * * *" --uri "$worker_url/tick?periodic=1" --http-method POST
  --oidc-service-account-email "$TICK_SA" --oidc-token-audience "$worker_url" --attempt-deadline 900s)
if gcloud scheduler jobs describe ctp-tick --location "$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http ctp-tick "${tick[@]}"
else
  gcloud scheduler jobs create http ctp-tick "${tick[@]}"
fi

say "Letting phones upload straight to the media bucket from $app_url"
cors="$(mktemp)"
cat >"$cors" <<JSON
[{"origin": ["$app_url"], "method": ["PUT", "GET", "HEAD"],
  "responseHeader": ["Content-Type", "Content-Range", "Range"], "maxAgeSeconds": 3600}]
JSON
gcloud storage buckets update "gs://$BUCKET" --cors-file="$cors"
rm -f "$cors"

say "Live at $app_url"
cat <<NOTE
For the Meta developer app, when you get to it:
  Valid OAuth redirect URI:      $app_url/auth/meta/callback
  Data deletion request URL:     $app_url/auth/meta/data-deletion
  Deauthorize callback URL:      $app_url/auth/meta/deauthorize
For the Google OAuth client (Sign in with Google):
  Authorised redirect URI:       $app_url/auth/google/callback
NOTE
