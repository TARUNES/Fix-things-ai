#!/usr/bin/env bash
# One-time Google Cloud setup. Safe to re-run (every step skips what already exists).
# Run in Cloud Shell or any shell with gcloud:   PROJECT_ID=my-project ./infra/setup.sh
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-south1}"          # Cloud Run region (Mumbai, near Chennai)
SA_NAME="${SA_NAME:-fixthings}"
BUCKET="${BUCKET:-${PROJECT_ID}-fixthings-docs}"
EMBED_DIM="${EMBED_DIM:-768}"
SA="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID" >/dev/null

echo "== Enabling APIs"
gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com firestore.googleapis.com \
  storage.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com logging.googleapis.com monitoring.googleapis.com

echo "== Firestore (Native mode)"
if ! gcloud firestore databases describe --database="(default)" >/dev/null 2>&1; then
  gcloud firestore databases create --location="$REGION" --type=firestore-native
fi

echo "== Firestore indexes (vector search + approvals inbox)"
# Vector search with a machine-family pre-filter, and without a filter.
gcloud firestore indexes composite create --collection-group=knowledge_chunks \
  --query-scope=COLLECTION \
  --field-config=field-path=machine_scope,array-config=contains \
  --field-config="field-path=embedding,vector-config={\"dimension\":\"${EMBED_DIM}\",\"flat\":\"{}\"}" \
  --async 2>/dev/null || echo "   (filtered vector index exists)"
gcloud firestore indexes composite create --collection-group=knowledge_chunks \
  --query-scope=COLLECTION \
  --field-config="field-path=embedding,vector-config={\"dimension\":\"${EMBED_DIM}\",\"flat\":\"{}\"}" \
  --async 2>/dev/null || echo "   (vector index exists)"
gcloud firestore indexes composite create --collection-group=pending_notes \
  --query-scope=COLLECTION \
  --field-config=field-path=status,order=ascending \
  --field-config=field-path=created_at,order=ascending \
  --async 2>/dev/null || echo "   (notes index exists)"

echo "== Document bucket"
gcloud storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://${BUCKET}" --location="$REGION" --uniform-bucket-level-access

echo "== Service account with least privilege"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name="FixThings runtime"
for role in roles/aiplatform.user roles/datastore.user roles/logging.logWriter \
            roles/monitoring.metricWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${SA}" \
    --role="$role" --condition=None >/dev/null
done
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="serviceAccount:${SA}" --role=roles/storage.objectAdmin >/dev/null

echo "== Secrets (generated once; change the passcode later with 'gcloud secrets versions add')"
make_secret() {
  local name="$1" value="$2"
  if ! gcloud secrets describe "$name" >/dev/null 2>&1; then
    printf '%s' "$value" | gcloud secrets create "$name" --data-file=- --replication-policy=automatic
    [ "$name" = "fixthings-supervisor-passcode" ] && echo "   Supervisor passcode: $value  (write it down)"
  fi
  gcloud secrets add-iam-policy-binding "$name" --member="serviceAccount:${SA}" \
    --role=roles/secretmanager.secretAccessor >/dev/null
}
make_secret fixthings-session-secret "$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')"
make_secret fixthings-supervisor-passcode "$(head -c 9 /dev/urandom | base64 | tr -d '\n/+=')"
make_secret fixthings-whatsapp-token "unset"

echo
echo "Done. Next:"
echo "  1. (Optional) store the WhatsApp token:"
echo "     printf '%s' 'EAAG...' | gcloud secrets versions add fixthings-whatsapp-token --data-file=-"
echo "  2. Deploy:  PROJECT_ID=$PROJECT_ID ./infra/deploy.sh"
echo "  3. Check the Live model is available:  python scripts/live_smoke.py"
