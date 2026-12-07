#!/usr/bin/env bash
# One-off: create everything the app needs in a Google Cloud project. Safe to run again;
# it skips what already exists and never overwrites a secret.
#
#   gcloud auth login
#   cp deploy/config.env.example deploy/config.env   # then fill it in
#   ./deploy/setup.sh
#   ./deploy/deploy.sh
#
# The project needs billing switched on. The database is the only thing that costs money
# while nobody is using the app; the web app and the worker scale to zero.
source "$(dirname "$0")/lib.sh"

say "Switching on the Google Cloud services"
gcloud services enable run.googleapis.com sqladmin.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com cloudscheduler.googleapis.com \
  storage.googleapis.com iamcredentials.googleapis.com

say "Container registry"
gcloud artifacts repositories describe "$REPO" --location="$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPO" --repository-format=docker --location="$REGION"

say "Service identities"
for name in ctp-web ctp-worker ctp-scheduler; do
  gcloud iam service-accounts describe "$name@$PROJECT_ID.iam.gserviceaccount.com" >/dev/null 2>&1 ||
    gcloud iam service-accounts create "$name" --display-name="Creator testing: ${name#ctp-}"
done

say "Database (the first time, this takes about ten minutes)"
if ! gcloud sql instances describe "$SQL_INSTANCE" >/dev/null 2>&1; then
  gcloud sql instances create "$SQL_INSTANCE" --database-version=POSTGRES_16 --edition=enterprise \
    --tier=db-f1-micro --region="$REGION" --storage-size=10 --storage-auto-increase \
    --backup-start-time=03:00 --deletion-protection
fi
gcloud sql databases describe ctp --instance="$SQL_INSTANCE" >/dev/null 2>&1 ||
  gcloud sql databases create ctp --instance="$SQL_INSTANCE"
if ! secret_exists ctp-database-url; then
  db_password="$(openssl rand -hex 24)"
  gcloud sql users create ctp --instance="$SQL_INSTANCE" --password="$db_password" 2>/dev/null ||
    gcloud sql users set-password ctp --instance="$SQL_INSTANCE" --password="$db_password"
  printf 'postgresql+psycopg://ctp:%s@/ctp?host=/cloudsql/%s' "$db_password" "$SQL_CONNECTION" |
    put_secret ctp-database-url
  unset db_password
fi

say "Private media bucket"
if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi

say "Secrets"
# Generated here, once. Changing the token key later would lock out every connected account.
secret_exists ctp-token-key ||
  python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode(),end='')" | put_secret ctp-token-key
secret_exists ctp-session-secret || openssl rand -hex 32 | tr -d '\n' | put_secret ctp-session-secret
# Asked for, never stored in a file. Press Enter to skip one and set it later with set-secret.sh.
secret_exists ctp-gemini-key || ask_secret ctp-gemini-key "Gemini API key"
secret_exists ctp-smtp-password || ask_secret ctp-smtp-password "SMTP password for sign-in emails"
secret_exists ctp-meta-app-secret || ask_secret ctp-meta-app-secret "Meta app secret (Enter to skip until the app exists)"
secret_exists ctp-google-client-secret ||
  ask_secret ctp-google-client-secret "Google OAuth client secret (Enter to skip; Google sign-in stays off without GOOGLE_CLIENT_ID)"

say "Permissions"
for sa in "$WEB_SA" "$WORKER_SA"; do
  for pair in "${SECRETS[@]}"; do
    gcloud secrets add-iam-policy-binding "${pair#*=}" --member="serviceAccount:$sa" \
      --role=roles/secretmanager.secretAccessor --condition=None >/dev/null
  done
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$sa" \
    --role=roles/cloudsql.client --condition=None >/dev/null
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$sa" \
    --role=roles/storage.objectAdmin >/dev/null
  # Lets the service sign short-lived media links as itself, so no key file exists anywhere.
  gcloud iam service-accounts add-iam-policy-binding "$sa" --member="serviceAccount:$sa" \
    --role=roles/iam.serviceAccountTokenCreator >/dev/null
done

say "Done. Next: ./deploy/deploy.sh"
