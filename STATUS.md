# FixThings: project status

Last updated: 4 Dec 2026. Update this file whenever a task changes state.

**Legend:** DONE = written and tested. CODE ONLY = written but never run for real (needs credentials, a device or Docker). TODO = not started.

## Where we are

Every part of the product is written: backend, operator screen, supervisor console, Docker image and Google Cloud scripts. Locally the whole flow works against the scripted stand-in model, including on a real uvicorn server with a real WebSocket (`scripts/smoke_call.py --serve`).

Nothing has yet touched the real services: Gemini Live, Firestore and WhatsApp are untested. The Docker build, the deploy scripts and the browser audio on a real phone are also untested. That is the next milestone.

**Tests:** 105 pass, three runs in a row with no flaky failures. `ruff check .` is clean.

## Task board

| # | Task | Status | Notes |
|---|------|--------|-------|
| 1 | Scaffold, config, quality gates | DONE | `.env.example`, `tasks.ps1`, `Makefile`, Dockerfile. **Docker build not run** (blocked here). |
| 2 | GCP provisioning, Live smoke test | CODE ONLY | `infra/setup.sh`, `scripts/live_smoke.py`. Never run: needs a GCP project. |
| 3 | Domain models and stores | DONE | **Firestore store has never run.** Needs the indexes from `setup.sh`. |
| 4 | Work orders, spare reservation | DONE | Idempotent; no oversell under concurrent calls. |
| 5 | Messaging, notify, escalate | DONE | Mocked HTTP only. **No real message sent yet.** |
| 6 | Machine resolver | DONE | |
| 7 | Corpus, ingestion, upload | DONE | Upload, re-index and delete tested through the API. |
| 8 | `retrieve_knowledge` | DONE | |
| 9 | Eval harness | DONE | See results below. |
| 10 | Voice WebSocket and Live bridge | CODE ONLY | Tested with the scripted model. **Real Gemini Live never contacted.** |
| 11 | Operator screen, audio, barge-in | CODE ONLY | `web/operator/`. Served and checked by tests (no inline scripts, touch sizes, contrast). **Mic, playback and barge-in never tried in a browser.** |
| 12 | System prompt, grounded answers | CODE ONLY | Real model behaviour unknown. |
| 13 | Read-back gate | DONE | A hazard blocks all writes. |
| 14 | One-call actions | DONE | |
| 15 | Hazard, downtime, handoff | DONE | Backend tested. Full-screen stop state built (UI, not device-tested). |
| 16 | Supervisor console and auth | DONE | `web/console/`. Login, throttling, join links and auth tested. UI checked by hand only. |
| 17 | Learning loop | DONE | Close-out, then edit, approve and retrieve tested. Reject is not indexed. |
| 18 | Admin setup | DONE | CRUD, CSV row errors, live reservations kept on edit, runtime rules tested. |
| 19 | Metrics and observability | PARTIAL | Metrics math and endpoint tested. Metrics view built. **Log-based metrics in Cloud Monitoring not set up.** |
| 20 | Resilience and privacy | DONE | Reconnect, session cap, model outage, failed messages and out-of-stock all tested. Transcripts only, no audio stored. |
| 21 | Single-command deployment | CODE ONLY | `infra/deploy.sh`, `cloudbuild.yaml`. Never run. |
| 22 | Noise test, README, demo | PARTIAL | README done. **Noise test, demo video and real-device run still TODO.** |

## Measured results (real numbers only)

Retrieval eval, **offline `hash` embedder on the synthetic corpus**:
- Hit rate: **19 / 20 (95%)**
- Correct refusals of off-topic queries: **3 / 4 (75%)**. The miss is "canteen la fan sathham varudhu" (score 0.31), which shares "fan" and "noise" with servo-fan tickets.

The corpus and the queries share vocabulary, and the hash embedder only matches words, so 95% overstates real performance. **The real number (genai embedder, real Tanglish) is not measured yet.** `infra/load_demo.sh` measures it.

End-to-end smoke test, local server with the scripted model: passes. It cites the 12 March ticket and CNC manual page 41, handles a priority correction and files WO-1000 after "aamaam". Latency numbers from the scripted model are meaningless.

Not measured: real time to first audio (p50/p95), cost per session, noise-test accuracy, Tanglish recognition.

## Known issues and risks

1. **One instance only.** The live console and call resume keep state in memory. The deploy pins `--max-instances=1`.
2. **Time to first audio is approximate.** It is measured from the last loud mic chunk, and constant hall noise keeps that timestamp fresh.
3. **Cost per session is not configured.** Set `COST_INR_PER_MILLION_TOKENS_IN/OUT` from Google's current pricing page.
4. **WhatsApp needs approved templates** (`work_order_alert`, `supervisor_alert`), with parameters in the order the code sends them: WO id, machine, priority, summary for work orders; severity, machine, reason for escalations.
5. **Live model and region are unverified on our project.** `scripts/live_smoke.py` checks both.
6. **Voice "yes" evidence is weak in loud rooms.** The backstops are the requirement that the read-back be fully spoken, the model's reported words, and the audit log.
7. **Hazard detection can false-alarm** on words like "burning". This is intentional.
8. **A stray `.` line appeared in `app/config.py` during development** (not written by us). It is removed. Check `git diff` on that file.
9. **The scripted stand-in model only understands simple typed phrases.** Do not judge the product's language understanding from it.

## Next milestone: first real run

Do these in order. Each needs a person with the access listed.

| Step | Needs | Done when |
|------|-------|-----------|
| 1. `infra/setup.sh` in Cloud Shell | GCP project with billing | Script finishes; passcode recorded |
| 2. `scripts/live_smoke.py` | Step 1 | Prints `RESULT: OK` and writes an audio file you can play |
| 3. `infra/deploy.sh` | Step 2 | `/healthz` responds on the Cloud Run URL |
| 4. `infra/load_demo.sh` | Step 3 | Eval with real embeddings printed; record the number above |
| 5. Phone call | Android phone, the join QR | Full demo story spoken end to end; barge-in works |
| 6. WhatsApp | Meta test number + approved templates | A real message lands on a phone |
| 7. Noise test | Factory noise recording, speaker | Accuracy and latency at about 85 dB recorded here |

## Where the team can pick up work

| Stream | Needs | Done when |
|--------|-------|-----------|
| **A. First real run** (steps 1 to 4 above) | GCP access | Live smoke OK, deployed, real eval number recorded |
| **B. Device testing** (step 5) | Android and iPhone | Audio, barge-in, wake lock and install-to-home-screen verified; fixes made |
| **C. WhatsApp** (step 6) | Meta Business account | Templates approved, real messages delivered |
| **D. Real plant data** | Manuals, tickets, chats from a plant | Uploaded via console; eval re-run with real queries |
| **E. Log-based metrics** | GCP access | Cloud Monitoring charts for `call_ended`, `escalation`, `gate_rejection` |
| **F. Demo prep** | Everything above | Noise-test results here, 3-minute script rehearsed, backup video |
| **G. Scale-out (later)** | Python | Event bus on Firestore or Pub/Sub, so `--max-instances` can be raised |

## Update: round 3 — voice mode, softer UI, dashboard widgets, café demo

**Done and tested (123 tests green, ruff clean, café smoke call passes end to end):**
- **Jarvis voice mode.** When the mic is on, the operator screen is a phone-call scene: a large
  orb that reacts to the audio level, a bilingual state line (கேட்கிறேன் / Listening, etc.), the
  assistant's words as subtitles one sentence at a time, and one Stop button. No chat bubbles,
  text box or chips in voice mode. The operator's own words are never shown. The read-back card
  and the red hazard overlay still appear on top. Text chat is unchanged.
- **Softer palette** (soft deep-slate bg, gentler blue accent, warmer greys), mirrored across the
  operator and console. Emoji icons replaced with line SVGs. WCAG AA holds (checked in tests).
- **Dashboard widgets.** A call now leads with labelled widgets (machine + status, what happened,
  parts, assigned to, how it was resolved, escalated, outcome); the transcript is behind a
  "Show conversation" toggle. New **Help** tab explains every part in plain words.
- **Café / cloud-kitchen demo data** replaces the CNC factory: espresso machines, oven, mixer,
  fryer, chiller, dishwasher. Demo story on Espresso Machine 1 (steam gone + water leak → group
  head gasket, 12 March ticket + espresso manual). Chiller relay is deliberately out of stock.
  Eval 18/20 on the offline embedder.

**Still needs a manual check on a real device/browser (cannot be verified in the sandbox):**
the orb animation, microphone capture, audio playback, browser text-to-speech, and a real
Gemini Live voice call. Run `scripts\live_smoke.py` for the model, then open the operator screen
on a phone over the Cloudflare HTTPS link.
