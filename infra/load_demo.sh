#!/usr/bin/env bash
# Load the SYNTHETIC demo data (machines, technicians, stock, manuals, tickets, chats) into
# Firestore with real embeddings. For a real plant, skip this and use the console Setup tab.
#   PROJECT_ID=my-project ./infra/load_demo.sh
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"

python3 -m venv /tmp/ft-venv >/dev/null 2>&1 || true
/tmp/ft-venv/bin/pip install -q -e .
export GOOGLE_CLOUD_PROJECT="$PROJECT_ID" GOOGLE_CLOUD_LOCATION="${AI_LOCATION:-us-central1}" \
       STORE_BACKEND=firestore EMBED_BACKEND=genai TEXT_BACKEND=genai
/tmp/ft-venv/bin/python -m app.cli ingest
/tmp/ft-venv/bin/python -m app.cli eval --out reports/eval-genai.json
