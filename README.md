# FixThings

**A voice assistant for machine operators.** A worker describes a problem in Tamil-English mix (Tanglish) — a clogged 3D-printer nozzle, a CNC fault, any machine. FixThings finds the likely fix in the site's own manuals, past tickets and repair chats, reads the work order back for a spoken "yes", then files it, reserves the spare part and messages the technician — in one call. Hazards go straight to a human supervisor.

The demo ships with a **3D print-farm** data set (FDM printers, a resin printer, a filament dryer) so anyone can follow it. Swap in your own documents for any site.

---

## Demo onboarding (read this first)

The supervisor console opens **straight to the dashboard with no passcode** in demo mode, so you can show it immediately.

```powershell
.\start.ps1
```

Then open:

| Screen | URL | Passcode |
|--------|-----|----------|
| Operator (voice/chat) | `http://localhost:8080/` | none |
| Supervisor dashboard | `http://localhost:8080/console/` | **none in demo** — it opens directly |

**About the passcode.** Demo mode (`OPEN_CONSOLE=true`, the default locally) needs no passcode. If you lock the console (`OPEN_CONSOLE=false`) or deploy to production, sign in with `SUPERVISOR_PASSCODE` — it defaults to **`fixthings`** locally, and `infra/setup.sh` generates a random one for a real deployment. Production refuses to start with the demo defaults.

A guided "what to say" script for the demo is in [docs/TRY_IT.md](docs/TRY_IT.md).

> **Project status:** the full product is built and tested end-to-end against a scripted stand-in for the model (125 automated tests). It has **not yet been run against real Gemini Live, Firestore or WhatsApp**, the Docker image has not been built, and the browser audio has not been checked on a physical phone. See [STATUS.md](STATUS.md) for exactly what is verified.

---

## What it does

1. **Understands the machine.** "Printer A1", "printer one" and "A1 printer" all resolve to the same machine. If it is unclear ("Printer A1 or A2?"), it asks and never guesses.
2. **Finds a grounded fix.** It searches manuals, tickets and repair chats and names every source it uses ("12 March ticket", "FDM printer manual page 7"). If nothing clears the relevance bar, it says there is no verified fix and offers the supervisor — it never invents one.
3. **Reads back before writing.** Nothing is filed until the operator says yes. Any correction restarts the read-back.
4. **Acts in one call.** Creates the work order, reserves the spare and messages the technician. Retries never create duplicates.
5. **Escalates hazards.** Smoke, fire, hot oil, a burning smell, sparks or an electric shock alert the supervisor immediately, at any step, and no repair steps are given while a hazard is active.
6. **Learns.** After a repair it asks what worked; a supervisor approves the note, and it becomes searchable in later calls.

## How it works

One FastAPI service, one container. The model only talks — **the app enforces the safety rules in code**, not just in the prompt.

```mermaid
flowchart LR
    OP[Operator phone] -- audio over WebSocket --> APP
    SUP[Supervisor browser] -- HTTPS + live events --> APP
    subgraph APP[FixThings: one FastAPI service]
        UI[Operator screen + console<br/>static files]
        CALL[Call controller<br/>hazard check, latency, reconnect]
        GATE[Read-back gate]
        TOOLS[Tools<br/>machine, retrieve, work order,<br/>spare, notify, escalate]
        API[REST API<br/>console, admin, metrics]
        CALL --> GATE --> TOOLS
        API --> TOOLS
    end
    CALL <-- audio + tool calls --> LIVE[Gemini Live]
    TOOLS --> DB[(Firestore or local file)]
    TOOLS --> MSG[WhatsApp / Telegram / Twilio]
```

**A call, step by step**

1. The operator opens the page; a short-lived token starts a WebSocket call.
2. Audio streams to Gemini Live. The model replies with audio and may call tools.
3. Every tool call passes through the app. Write tools (`create_work_order`, `reserve_spare`, `notify_technician`) are rejected unless the read-back was spoken, the operator answered, and `confirm_read_back` matches the current draft.
4. The app independently scans the transcript for hazard words. On a hit it escalates and blocks all writes for that call, even if the model missed it.
5. Transcript, sources, actions and latency stream live to the supervisor console.

### The rules the code enforces

| Rule | Where |
|------|-------|
| No fix without a source | `retrieve_knowledge` returns `no_verified_fix` below the relevance threshold |
| No write before a spoken yes | `app/voice/state.py` (the read-back gate) |
| A correction restarts the read-back | a new draft invalidates any earlier confirmation |
| Never guess the machine | `app/tools/machines.py` returns two candidates when names are close |
| Hazard means a human | transcript scan in `app/voice/call.py`; the gate refuses writes while a hazard is active |
| No duplicate work orders | idempotency key per call and draft |
| New knowledge needs approval | notes stay `pending` until a supervisor approves |

## Quick start (local)

Requires Python 3.12. For real voice you need two free keys — a Gemini API key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and a Telegram bot token from `@BotFather` (no card needed). Without keys, set `LIVE_BACKEND=fake` to try the whole flow with a scripted stand-in model.

```powershell
.\start.ps1           # installs, checks the keys, starts, opens both screens
.\start.ps1 -Phone    # also opens a public https link so a phone can use the mic
```

The first run creates `.env` and opens it; paste the two keys in and run again. The first start indexes the knowledge base, which takes a minute or two; after that it starts in seconds. Developer tasks (tests, lint, eval) are in `.\tasks.ps1`, or `make` on Linux/macOS.

**On the operator screen**, tap the **mic** and speak — voice mode is a phone-call scene with the assistant's words shown as subtitles — or type in the box. Try: `Printer A1 la nozzle block aagudhu, under extrusion`, then `aamaam`. Type `smoke varudhu` during a call to see the hazard screen.

Voice and text share the same Gemini session, tools, read-back gate and hazard rules. Turn either on or off, and set the voice, language, greeting and noise sensitivity, under **console → Setup → Voice & chat**.

To exercise the whole flow against a real server in one command:

```powershell
.\.venv\Scripts\python scripts\smoke_call.py --serve
```

## Deploy to Google Cloud

The whole product is one Cloud Run service. From [Cloud Shell](https://shell.cloud.google.com) (it already has `gcloud` and credentials):

```bash
git clone <your repo> && cd Fix-things-ai
export PROJECT_ID=your-project-id

./infra/setup.sh                 # once: APIs, Firestore + vector indexes, bucket, service account, secrets
python3 scripts/live_smoke.py    # verify the Live model id and region for your project
./infra/deploy.sh                # build and deploy; prints the operator and console URLs
./infra/load_demo.sh             # optional: index the demo data with real embeddings
```

`setup.sh` prints a generated supervisor passcode once — write it down. The deploy sets `APP_ENV=prod` and `OPEN_CONSOLE=false`, so the deployed console **requires that passcode**.

After deploying: open `<url>/console/`, sign in, and under **Setup** add your machines, technicians and stock (or import CSVs) and upload your manuals, tickets and chats. Under **Operator sign-in** create a QR code for each operator phone. To send real WhatsApp messages, store the token (command shown by `setup.sh`) and redeploy with `MESSENGER=whatsapp WHATSAPP_PHONE_NUMBER_ID=... SUPERVISOR_CONTACT=+91... ./infra/deploy.sh`. For deploy-on-push, wire the repo to a Cloud Build trigger with [`cloudbuild.yaml`](cloudbuild.yaml).

The service runs as one instance (`--max-instances=1`), because the live console and call resume keep state in memory; one instance handles ~20 concurrent calls (see [Known limitations](#known-limitations)).

## Configuration

All settings are environment variables (or a `.env` file); nothing deployment-specific is hard-coded. Full list in [`app/config.py`](app/config.py). The main ones:

| Setting | Default | Purpose |
|---------|---------|---------|
| `APP_ENV` | `local` | `prod` enforces real secrets and turns off demo conveniences |
| `OPEN_CONSOLE` | `true` | demo: console opens with no passcode. Must be `false` in prod |
| `OPEN_OPERATOR_ACCESS` | `true` | demo: operators can start calls without a join link. `false` in prod |
| `LIVE_BACKEND` | `fake` | `genai` uses real Gemini Live; `fake` is the scripted stand-in |
| `LIVE_MODEL` | *(endpoint default)* | verify the id and region before relying on it |
| `EMBED_BACKEND` | `hash` | `hash` is offline/word-match; `genai` is real multilingual retrieval |
| `STORE_BACKEND` | `file` | `memory`, `file` or `firestore` |
| `MESSENGER` | `log` | `log` records only; also `whatsapp`, `twilio`, `telegram` |
| `GEMINI_API_KEY` | empty | AI Studio key (free tier) for Live, embeddings and query rewrite |
| `SUPERVISOR_PASSCODE` | `fixthings` | console login when `OPEN_CONSOLE=false`; required in prod |
| `SUPERVISOR_CONTACT` | empty | where escalations are sent |
| `DOWNTIME_ESCALATION_MINUTES` | `120` | longer estimated downtime escalates |
| `MAX_SESSION_SECONDS` | `300` | hard cap on one call |

For real Google services set `GEMINI_API_KEY` (or `GOOGLE_CLOUD_PROJECT`), `LIVE_BACKEND=genai`, `EMBED_BACKEND=genai`, `TEXT_BACKEND=genai`, then re-run `python -m app.cli ingest` so documents are embedded with the real model. `scripts/check_keys.py` verifies both keys and lists Telegram chat ids.

## Using your own data

Replace the synthetic demo data (it is fictional and not for real maintenance):

| What | Format |
|------|--------|
| Manuals | PDF with selectable text (scanned PDFs need OCR first) |
| Tickets | CSV or JSON with columns like `ticket_id, date, machine, symptom, root_cause, fix, parts_used` |
| Repair chats | WhatsApp "Export chat" `.txt` file |
| Machines, technicians, spare parts | console **Setup** tab: add rows or import CSV (list fields separated by `;`) |

Add each machine's **spoken names** (`printer one`, `A1 printer`) so the agent recognises how operators actually say it, and asks when two names are close. Technician numbers in the demo data are placeholders and are never messaged.

## Project layout

```
app/
  main.py            app factory, security headers, static UI mounts
  config.py          all settings
  container.py       wires services together
  voice/             call controller, read-back gate, hazard check, tool router,
                     prompt, Gemini Live backend, scripted fake backend
  tools/             work orders, spare reservation, machine resolver, lookups, notify, escalate
  retrieval/         embeddings, query rewrite, search, citations, eval
  ingest/            PDF/ticket/chat parsing, chunking, indexing
  api/               operator session + WebSocket, supervisor console, admin
  adapters/          messaging providers, document storage
  domain/            data models and stores (memory, file, Firestore)
web/
  operator/          operator screen: voice (orb + subtitles) and chat, read-back, hazard screen
  console/           supervisor dashboard: floor, calls, approvals, work orders, metrics, setup, help
data/                synthetic print-farm corpus, seed data, eval set, generator
infra/               setup.sh, deploy.sh, load_demo.sh (Google Cloud)
scripts/             check_keys.py, live_smoke.py, smoke_call.py
tests/               unit and end-to-end tests
Dockerfile, cloudbuild.yaml, start.ps1, tasks.ps1, Makefile
```

Both UIs are plain HTML, CSS and ES modules — no build step, no external requests.

## The two screens

Calm Spatial / visionOS glass on a soft deep-slate background; one accent colour, red reserved for hazards; crisp line icons, never emoji.

**Operator screen** (a phone; gloves, glare, noise):
- **Voice is a phone-call scene:** a large orb that reacts to sound, one bilingual state line (*கேட்கிறேன் / Listening*), and the assistant's words as subtitles one sentence at a time, with a single **Stop** button. The operator's own words are not shown — only the assistant's.
- **Chat** is a message thread with quick-reply chips and a speaker button to hear a reply; only one voice plays at a time.
- The read-back shows as large text with **Yes** / **Change** as a backup to voice. A hazard turns the whole screen red: *Stop the machine*.
- Tamil by default with an English toggle; the screen stays awake in a call; vibration marks state changes.

**Supervisor dashboard** (a desk):
- **Floor** board: every machine as a card coloured by state (running / open job / down).
- A call leads with **widgets** — machine + status, what happened, parts, who is assigned, how it was resolved, escalated — with the full transcript tucked behind "Show conversation".
- **Approvals** work like an inbox: <kbd>J</kbd>/<kbd>K</kbd> move, <kbd>E</kbd> edit, <kbd>A</kbd> approve, <kbd>R</kbd> reject.
- A **Help** tab explains every part in plain language; a red bar appears on any escalation.

Text contrast meets WCAG AA (checked in `tests/test_web.py`).

## Testing

```powershell
.\.venv\Scripts\python -m pytest -q --timeout=25
.\.venv\Scripts\python -m ruff check .
```

The voice-flow tests drive the real WebSocket, controller, gate and stores with only the model scripted: happy path, corrections, writes without confirmation, hazards, long downtime, barge-in, reconnect, session cap, model outage, failed messages, out-of-stock and latency. API tests cover the open/locked console, join links, approvals, setup, document upload and metrics. Browser audio is not automated — test it on a real phone.

## Measured results

Retrieval eval (`python -m app.cli eval`), offline `hash` embedder on the synthetic corpus:

| Measure | Result |
|---------|--------|
| Correct source in top 5 for 20 Tanglish queries | 20 / 20 |
| Off-topic queries correctly refused | 3 / 4 |

These flatter the system: the queries and corpus share vocabulary and the offline embedder only matches words. The result with the real embedder on real documents is **not measured yet**, nor are time-to-first-audio, cost per session or noise-test accuracy.

## Known limitations

- **Gemini Live is not yet verified end-to-end.** The config validates against the SDK; run `scripts/live_smoke.py` to confirm the model and region for your key.
- **Docker image and `infra/` scripts have not been run.** Written to current `gcloud` docs; expect small first-run fixes.
- **Browser audio untested on a physical phone.** Mic capture, playback, the orb and wake lock need a check on Android Chrome and iOS Safari (iOS needs HTTPS for the mic; Cloud Run provides it).
- **Single instance.** The live console and call resume hold state in memory, so the deploy pins `--max-instances=1`. Scaling out needs the event bus on Firestore or Pub/Sub.
- **WhatsApp needs approved templates** (`work_order_alert`, `supervisor_alert`). Telegram works without approval and is easiest for a demo.
- **Hazard detection errs toward false alarms** — a missed hazard is worse than a false one.

## Safety note

This is decision support, not a safety system. A supervisor owns every escalation. Do not rely on it for lock-out/tag-out or any life-safety function.
