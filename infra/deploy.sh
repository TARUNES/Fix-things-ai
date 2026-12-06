#!/usr/bin/env bash
# Build and deploy the single FixThings service to Cloud Run.
#   PROJECT_ID=my-project ./infra/deploy.sh
# Optional: REGION, LIVE_LOCATION, MESSENGER (log|whatsapp|twilio|telegram),
#           WHATSAPP_PHONE_NUMBER_ID, SUPERVISOR_CONTACT, PLANT_NAME, MIN_INSTANCES
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-south1}"
LIVE_LOCATION="${LIVE_LOCATION:-us-central1}"   # where the Live model is available (verify)
AI_LOCATION="${AI_LOCATION:-us-central1}"
SERVICE="${SERVICE:-fixthings}"
SA="${SA_NAME:-fixthings}@${PROJECT_ID}.iam.gserviceaccount.com"
BUCKET="${BUCKET:-${PROJECT_ID}-fixthings-docs}"
MESSENGER="${MESSENGER:-log}"
MIN_INSTANCES="${MIN_INSTANCES:-1}"

ENV_VARS=(
  "APP_ENV=prod"
  "GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
  "GOOGLE_CLOUD_LOCATION=${AI_LOCATION}"
  "LIVE_BACKEND=genai"
  "LIVE_LOCATION=${LIVE_LOCATION}"
  "LIVE_MODEL=${LIVE_MODEL:-gemini-live-2.5-flash-native-audio}"
  "TEXT_BACKEND=genai"
  "EMBED_BACKEND=genai"
  "STORE_BACKEND=firestore"
  "BLOB_BACKEND=gcs"
  "GCS_BUCKET=${BUCKET}"
  "MESSENGER=${MESSENGER}"
  "OPEN_OPERATOR_ACCESS=false"
  "OPEN_CONSOLE=false"
  "AUTO_SEED_DEMO=false"
  "PLANT_NAME=${PLANT_NAME:-Demo Plant}"
)
[ -n "${SUPERVISOR_CONTACT:-}" ] && ENV_VARS+=("SUPERVISOR_CONTACT=${SUPERVISOR_CONTACT}")
[ -n "${WHATSAPP_PHONE_NUMBER_ID:-}" ] && ENV_VARS+=("WHATSAPP_PHONE_NUMBER_ID=${WHATSAPP_PHONE_NUMBER_ID}")

SECRETS="SESSION_SECRET=fixthings-session-secret:latest,SUPERVISOR_PASSCODE=fixthings-supervisor-passcode:latest"
[ "$MESSENGER" = "whatsapp" ] && SECRETS="${SECRETS},WHATSAPP_TOKEN=fixthings-whatsapp-token:latest"

# A ^|^ delimiter lets values contain commas.
ENV_ARG="^|^$(IFS='|'; echo "${ENV_VARS[*]}")"

# --max-instances=1: the live console and call resume use in-process state (see README).
# --no-cpu-throttling + --timeout=3600: long-lived WebSocket voice calls.
gcloud run deploy "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" --source=. \
  --service-account="$SA" \
  --allow-unauthenticated \
  --set-env-vars="$ENV_ARG" \
  --set-secrets="$SECRETS" \
  --min-instances="$MIN_INSTANCES" --max-instances=1 \
  --concurrency=40 --timeout=3600 --no-cpu-throttling \
  --session-affinity --cpu=1 --memory=1Gi

URL="$(gcloud run services describe "$SERVICE" --region="$REGION" --format='value(status.url)')"
echo
echo "== Smoke test"
curl -fsS "${URL}/healthz" && echo
echo "Operator app:       ${URL}/"
echo "Supervisor console: ${URL}/console/"
echo "Load the demo data (optional, from this shell):  PROJECT_ID=$PROJECT_ID ./infra/load_demo.sh"
