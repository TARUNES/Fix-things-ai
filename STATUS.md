# FixThings: project status

Last updated: 4 Dec 2026. Update this file whenever a task changes state.

**Legend:** DONE = written and tested here. CODE ONLY = written, not yet verified end to end. TODO = not started.

## Where we are

The backend is written: data layer, tools, retrieval, ingestion, voice controller, read-back gate, hazard escalation, and the REST/admin APIs. **The web UIs, Dockerfile, deploy scripts and README do not exist yet**, so the product cannot be used end to end.

**Test state (be honest about this):**
- Passing in earlier runs: config, store, core tools, messaging, knowledge/eval, gate/hazard (about 44 tests), and 11 of the voice-flow tests.
- **No clean full-suite run has finished yet.** The last attempt was cancelled.
- Never run: voice-flow tests for close-out (a bug was fixed but not re-run), resume, session cap, live outage, notification failure, out-of-stock, button confirm, and console auth.
- Run first: `.\.venv\Scripts\python -m pytest -q --timeout=25`

## Task board

| # | Task | Status | Notes |
|---|------|--------|-------|
| 1 | Scaffold, config, quality gates | PARTIAL | Config, logging, healthz and ruff/pytest are done. **Missing:** Dockerfile, Makefile / `tasks.ps1`, `.env.example` file. |
| 2 | GCP provisioning, Live smoke test | TODO | No `infra/` scripts and no `scripts/live_smoke.py`. `gcloud` is not installed on this machine. |
| 3 | Domain models and stores | DONE | Memory, file and Firestore stores. **Firestore store has never run** (no emulator or project). |
| 4 | Work orders, spare reservation | DONE | Idempotency and no-oversell tested, including concurrent threads. |
| 5 | Messaging, notify, escalate | DONE | WhatsApp, Twilio, Telegram and log adapters tested with mocked HTTP. **Never sent a real message.** |
| 6 | Machine resolver | DONE | Ambiguity returns two candidates instead of guessing. |
| 7 | Corpus, ingestion, upload | DONE | Generator, parsers, chunking and CLI work. The upload endpoint is written but untested. |
| 8 | `retrieve_knowledge` | DONE | Query rewrite, machine filter, threshold, spoken citations. |
| 9 | Eval harness | DONE | See results below. |
| 10 | Voice WebSocket and Live bridge | CODE ONLY | Works against the scripted fake model. **Real Gemini Live never contacted.** The config validates against the SDK offline. |
| 11 | Operator screen, audio, barge-in | TODO | `web/operator/` is empty. Needs AudioWorklet capture (16 kHz), 24 kHz playback queue, state word, captions, read-back with Yes/Correct, full-screen hazard state, PWA. |
| 12 | System prompt, grounded answers | CODE ONLY | Prompt and 10 tool declarations written. Behaviour with the real model is unknown. |
| 13 | Read-back gate | DONE | Enforced in code and tested. A hazard now blocks all writes (found by a test). |
| 14 | One-call actions behind the gate | DONE | Tested with the scripted model. |
| 15 | Hazard, downtime, unintelligible handoff | PARTIAL | Backend done and tested. The full-screen stop state needs the UI (task 11). |
| 16 | Supervisor console and auth | PARTIAL | Login, SSE events and calls API written. Auth checks tested. **No UI** (`web/console/` empty). |
| 17 | Learning loop | PARTIAL | Close-out note and approve/reject/edit API written. **Untested.** No Approvals UI. |
| 18 | Admin setup | PARTIAL | CRUD, CSV import, document upload, runtime settings APIs written. **No tests, no UI.** |
| 19 | Metrics and observability | PARTIAL | `compute_metrics` and `/api/metrics` written, **no tests**. Structured logs exist. Log-based metrics and the Metrics view are TODO. |
| 20 | Resilience and privacy | CODE ONLY | Reconnect, session cap and failure handling written. Tests for them have not been run. Real Live session resumption is unverified. |
| 21 | Single-command deployment | TODO | No Dockerfile, no `cloudbuild.yaml`, no deploy script. |
| 22 | Noise test, README, demo assets | TODO | No README. No noise test has been run. |

## Measured results (real numbers only)

Retrieval eval, **offline `hash` embedder on the synthetic corpus**:
- Hit rate: **19 / 20 (95%)**
- Correct refusals of off-topic queries: **3 / 4 (75%)**. The miss is "canteen la fan sathham varudhu" (0.31), which shares the words "fan" and "noise" with servo-fan tickets.

**Read this carefully:** the corpus and queries were written by the same author with shared vocabulary, and the hash embedder is lexical only. 95% overstates real performance. **The number that matters (real `genai` embedder, Tanglish queries) is not measured yet.**

Not measured at all: time to first audio (p50/p95), cost per session, noise-test accuracy, Tanglish recognition accuracy.

## Known issues and risks

1. **Live console only sees calls on one instance.** The event bus is in-process. Deploy with `max-instances=1`, or replace the bus with a Firestore listener.
2. **Time-to-first-audio is approximate.** It is measured from the last loud audio chunk, and a noisy hall keeps that timestamp fresh. Needs a better end-of-speech signal.
3. **Cost per session is not configured.** Set `COST_INR_PER_MILLION_TOKENS_IN/OUT` from Google's current pricing page. Until then the console shows no cost.
4. **WhatsApp business-initiated messages need approved templates** (`work_order_alert`, `supervisor_alert`). Seed technician numbers are placeholders and are never messaged.
5. **Live model and region are unverified on your project.** Default is `gemini-live-2.5-flash-native-audio` (confirmed in the Vertex AI docs). Region availability is unchecked.
6. **Gate "yes" evidence is weak in loud rooms.** The code requires the read-back to be spoken and some operator input afterwards. Loud audio counts as input. The model's reported words and the audit log are the backstop.
7. **A stray `.` line appeared in `app/config.py` during the session** (not written by us). It was removed. Check `git diff` on that file before committing.
8. **Hazard detection can false-alarm** (it matches "burning" or "fire" in any context). This is intentional: misses are worse than false alarms.

## Where the team can pick up work

These streams are independent. Each can start now.

| Stream | Tasks | Needs | Done when |
|--------|-------|-------|-----------|
| **A. Operator screen** | 11, 15 (UI part) | Frontend skill. Works against the fake model (`LIVE_BACKEND=fake`, `?debug=1` text input). | A phone can complete a scripted call: big state word, captions, read-back with Yes/Correct, full-screen stop state, installable. |
| **B. Supervisor console UI** | 16, 17, 18, 19 (UI parts) | Frontend skill. APIs already exist. | List-and-detail console, approvals inbox with A/E/R keys, admin tables with CSV import, metrics numbers. |
| **C. Verify the real model** | 2, 10, 12, 20 | A GCP project with Vertex AI billing. | `scripts/live_smoke.py` round-trips audio, then one full real call (gate, tools, barge-in). |
| **D. Deploy** | 1 (rest), 21 | Docker, a GCP project. | `make deploy` / Cloud Build trigger yields one Cloud Run service; smoke test passes. |
| **E. Tests for untested code** | 7, 17, 18, 19, 20 | Python skill, no credentials. | Tests for upload, approvals, CSV import (row errors), metrics, and the voice-flow cases never run. |
| **F. Real data and messaging** | 5, 9 | WhatsApp Business setup, real manuals/tickets/chats. | A real WhatsApp message lands; eval re-run with the real embedder and real documents. |
| **G. Docs and demo** | 22 | Everything above. | README, noise-test results, demo script, backup video. |

Suggested order: **E** first (cheap, finds bugs), then **A + B in parallel**, with **C** as soon as someone has GCP access. **D** and **G** come last.

## How to run what exists

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python data/generate.py                 # regenerate the synthetic corpus (optional)
.\.venv\Scripts\python -m app.cli ingest               # seed + index the corpus
.\.venv\Scripts\python -m app.cli eval                 # retrieval hit rate
.\.venv\Scripts\python -m pytest -q --timeout=25       # tests
```
