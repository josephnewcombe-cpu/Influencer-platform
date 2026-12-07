#!/usr/bin/env bash
# Change one secret, typed at a hidden prompt, then redeploy so the app picks it up.
#   ./deploy/set-secret.sh ctp-meta-app-secret
# Names: ctp-gemini-key, ctp-smtp-password, ctp-meta-app-secret, ctp-google-client-secret
source "$(dirname "$0")/lib.sh"
name="${1:?Which secret? e.g. ctp-meta-app-secret}"
case "$name" in
  ctp-gemini-key | ctp-smtp-password | ctp-meta-app-secret | ctp-google-client-secret) ;;
  *) echo "Refusing to overwrite $name: the app generated it and depends on it not changing." >&2; exit 1 ;;
esac
ask_secret "$name" "New value for $name"
echo "Stored. Run ./deploy/deploy.sh to start using it."
