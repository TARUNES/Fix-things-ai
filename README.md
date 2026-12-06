# FixThings

A voice assistant for machine operators and floor staff. A worker describes a problem in Tamil-English mix (Tanglish) — on a café espresso machine, a factory CNC, any machine. The assistant finds the likely fix in past tickets, repair chats and manuals, reads the work order back, and after a spoken "yes" files it, reserves the spare part and messages the technician. Hazards go straight to a human supervisor. The demo ships with a café / cloud-kitchen data set so anyone can follow it; swap in your own data for any site.

> **Project status:** the full product is built: backend, operator screen, supervisor console, Docker image and deploy scripts. It is tested end to end against a scripted stand-in for the model. **It has not yet been run against real Gemini Live, Firestore or WhatsApp, and the Docker image has not been built.** See [STATUS.md](STATUS.md) for exactly what is verified.

## What it does

1. **Understands the machine.** "Espresso Machine 1", "coffee machine 1" and "espresso one" all resolve to the same machine. If it is unclear ("Espresso Machine 1 or 2?"), the agent asks and never guesses.
2. **Finds a grounded fix.** It searches manuals, tickets and repair chats and names every source it uses ("12 March ticket", "espresso manual page 7"). If nothing is relevant enough, it says there is no verified fix and offers the supervisor.
3. **Reads back before writing.** Nothing is filed until the operator says yes. Any correction restarts the read-back.
4. **Acts in one call.** Creates the work order, reserves the spare and messages the technician. Retries never create duplicates.
5. **Escalates hazards.** Sparks, smoke, fire, hot oil, burning smell or electric shock alert the supervisor immediately, at any step.
6. **Learns.** After a repair the agent asks what worked. A supervisor approves the note, and it becomes searchable in later calls.

## How it works

One FastAPI app, one container. The model only talks; **the app enforces the rules in code**.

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
    CALL <-- audio + tool calls --> LIVE[Gemini Live<br/>Vertex AI]
    TOOLS --> DB[(Firestore or local file)]
    TOOLS --> MSG[WhatsApp / Twilio / Telegram]
```

**A call, step by step**

1. The operator opens the page and a short-lived token starts a WebSocket call.
2. Audio goes to Gemini Live. The model answers with audio and may call tools.
3. Every tool call passes through the app. Write tools (`create_work_order`, `reserve_spare`, `notify_technician`) are rejected unless the read-back was spoken, the operator answered, and `confirm_read_back` matches the current draft.
4. The app also scans what the operator said for hazard words. If it finds one, it escalates and blocks all writes for that call, even if the model missed it.
5. Events (transcript, sources, actions, latency) stream to the supervisor console.

### The rules the code enforces

| Rule | Where it is enforced |
|------|----------------------|
| No fix without a source | `retrieve_knowledge` returns `no_verified_fix` below the relevance threshold |
| No write before a spoken yes | `app/voice/state.py` (the gate) |
| A correction restarts the read-back | A new draft invalidates any earlier confirmation |
| Never guess the machine | `app/tools/machines.py` returns two candidates when close |
| Hazard means a human | Hazard scan in `app/voice/call.py`; the gate refuses writes while a hazard is active |
| No duplicate work orders | Idempotency key per call and draft |
| New knowledge needs approval | Notes stay `pending` until a supervisor approves |

## Quick start (local, no Google account needed)

Requires Python 3.12 and two free keys: a Gemini API key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and a Telegram bot token from `@BotFather`. No card needed.

```powershell
.\start.ps1           # installs, checks the keys, starts, opens both screens
.\start.ps1 -Phone    # same, plus a public https link so a phone can use the mic
```

The first run creates `.env` and opens it; paste the two keys in and run it again. The first start indexes the knowledge base with Gemini, which can take a few minutes. After that it starts in seconds.

Developer tasks (tests, lint, eval) are in `.\tasks.ps1`, or `make` on Linux/macOS.

Then open:

| Page | URL | What to do |
|------|-----|------------|
| Operator screen | `http://localhost:8080/` | Tap the **mic** and speak (a phone-call scene with the assistant's words as subtitles), or type in the box. Try: `Espresso machine 1 la steam varala, water leak aagudhu`, then `aamaam` |
| Supervisor console | `http://localhost:8080/console/` | Passcode `fixthings`. Watch calls live on the **Floor** board; approve notes under **Approvals**; read the **Help** tab |

Voice and text use the same Gemini session, tools, read-back gate and hazard rules. Turn voice or chat on or off, and set the voice, language, greeting and noise sensitivity, under **console → Setup → Voice & chat**. A full walkthrough of what to say is in [docs/TRY_IT.md](docs/TRY_IT.md).

In local mode a scripted stand-in replaces the model (`LIVE_BACKEND=fake`). It is a rule-based demo agent, not a language model: it only understands simple phrases like the one above. It exists so the whole flow (read-back gate, tools, hazards, console) can be tried without credentials. Type `spark varudhu` during a call to see the hazard screen.

Local defaults: supervisor passcode `fixthings`, operators need no join link. **Never use these in production.** Production mode refuses to start with them.

To check the whole flow against a real server in one command:

```powershell
.\.venv\Scripts\python scripts\smoke_call.py --serve
```

## Deploy to Google Cloud

The whole product is one Cloud Run service. Run these from [Cloud Shell](https://shell.cloud.google.com), which already has `gcloud` and credentials:

```bash
git clone <your repo> && cd Fix-things-ai
export PROJECT_ID=your-project-id

./infra/setup.sh                 # once: APIs, Firestore + vector indexes, bucket, service account, secrets
python3 scripts/live_smoke.py    # check the Live model ID and region work for your project
./infra/deploy.sh                # build and deploy; prints the operator and console URLs
./infra/load_demo.sh             # optional: load the synthetic demo data with real embeddings
```

`setup.sh` prints the generated supervisor passcode once. Write it down.

After deploying:

1. Open `<url>/console/`, sign in, go to **Setup**, and add your machines, technicians and stock (or import CSVs). Upload manuals, ticket exports and chat exports under **Documents**.
2. Go to **Join link** and create a QR code for each operator phone. Operators scan it once and can then add the page to their home screen.
3. To send real WhatsApp messages, store the token (`setup.sh` shows the command), then redeploy with `MESSENGER=whatsapp WHATSAPP_PHONE_NUMBER_ID=... SUPERVISOR_CONTACT=+91... ./infra/deploy.sh`.

For deploy-on-push, connect the repo to a Cloud Build trigger using [`cloudbuild.yaml`](cloudbuild.yaml) (instructions at the top of that file).

The service runs as one instance (`--max-instances=1`), because the live console and call resume keep state in memory. One instance handles about 20 concurrent calls; see [Known limitations](#known-limitations).

## Configuration

All settings are environment variables (or a `.env` file). Nothing deployment-specific is hard-coded. The full list is in [`app/config.py`](app/config.py). The main ones:

| Setting | Default | Purpose |
|---------|---------|---------|
| `APP_ENV` | `local` | `prod` enforces real secrets and turns off debug features |
| `LIVE_BACKEND` | `fake` | `genai` uses Gemini Live on Vertex AI |
| `LIVE_MODEL` | `gemini-live-2.5-flash-native-audio` | Verify the model ID and region before relying on it |
| `EMBED_BACKEND` | `hash` | `hash` works offline but only matches words. Use `genai` for real Tamil-to-English retrieval |
| `STORE_BACKEND` | `file` | `memory`, `file` or `firestore` |
| `MESSENGER` | `log` | `log` only records messages. Also `whatsapp`, `twilio`, `telegram` |
| `SESSION_SECRET`, `SUPERVISOR_PASSCODE` | dev values | Required in `prod` |
| `SUPERVISOR_CONTACT` | empty | Where escalations are sent |
| `DOWNTIME_ESCALATION_MINUTES` | `120` | Longer estimated downtime escalates |
| `MAX_SESSION_SECONDS` | `300` | Hard cap on one call |

To use real Google services, set `GOOGLE_CLOUD_PROJECT`, `LIVE_BACKEND=genai`, `EMBED_BACKEND=genai` and `TEXT_BACKEND=genai`, then re-run `python -m app.cli ingest` so documents are embedded with the real model.

## Using your own data

Replace the synthetic demo data (it is fictional and must not be used for real maintenance):

| What | Format |
|------|--------|
| Manuals | PDF with selectable text. Scanned PDFs need OCR first |
| Tickets | CSV or JSON with columns like `ticket_id, date, machine, symptom, root_cause, fix, parts_used` |
| Repair chats | WhatsApp "Export chat" `.txt` file |
| Machines, technicians, inventory | Console **Setup** tab: add rows or import CSV (list fields use `;`) |

Each machine's **spoken names** matter: add how operators actually say it (`coffee machine 1`, `espresso one`). The agent asks rather than guesses when two names are close.

Technician numbers in the demo data are placeholders. The app never messages them.

## Project layout

```
app/
  main.py            App factory, security headers, static UI mounts
  config.py          All settings
  container.py       Wires services together
  voice/             Call controller, read-back gate, hazard check, tool router,
                     prompt, Gemini Live backend, scripted fake backend
  tools/             Work orders, spare reservation, machine resolver, notify, escalate
  retrieval/         Embeddings, query rewrite, search, citations, eval
  ingest/            PDF/ticket/chat parsing, chunking, indexing
  api/               Operator session + WebSocket, supervisor console, admin
  adapters/          Messaging providers, document storage
  domain/            Data models and stores (memory, file, Firestore)
web/
  operator/          Operator screen (PWA): mic capture, playback, read-back, hazard screen
  console/           Supervisor console: calls, approvals, work orders, metrics, setup, join links
data/                Synthetic demo corpus, seed data, eval set, generator
infra/               setup.sh, deploy.sh, load_demo.sh (Google Cloud)
scripts/             live_smoke.py (check Gemini Live), smoke_call.py (end-to-end check)
tests/               Unit and end-to-end tests
Dockerfile, cloudbuild.yaml, tasks.ps1, Makefile
```

Both UIs are plain HTML, CSS and ES modules with no build step and no external requests.

## Design of the two screens

Both screens use a calm Spatial / visionOS glass look on a soft deep-slate background; one accent colour, red reserved for hazards; line icons, never emoji.

**Operator screen** (a phone, gloved hands, glare, noise):
- **Voice mode is a phone-call scene:** a large orb that reacts to sound, one state line (*கேட்கிறேன் / Listening*, *பேசுகிறேன் / Speaking*), the assistant's words as subtitles one sentence at a time, and a single **Stop** button. Your own words are not shown — only the assistant's.
- **Chat mode** is a normal message thread with a text box and quick-reply chips, and a speaker button to hear a reply aloud. Only one voice plays at a time.
- The read-back shows as large text with **Yes** and **Change** buttons (backup to voice). A hazard turns the whole screen red: *Stop the machine*.
- Tamil by default with an English toggle; the screen stays awake in a call; vibration marks state changes.

**Supervisor console** (a desk):
- **Floor** board: every machine as a card coloured by state (running / open job / down).
- A call leads with **widgets** — machine + status, what happened, parts, who is assigned, how it was resolved, escalated — with the full transcript tucked behind "Show conversation".
- **Approvals** work like an inbox: <kbd>J</kbd>/<kbd>K</kbd> to move, <kbd>E</kbd> edit, <kbd>A</kbd> approve, <kbd>R</kbd> reject.
- A **Help** tab explains every part in plain language. A red bar appears on any escalation.

Text contrast meets WCAG AA (checked in `tests/test_web.py`).

## Testing

```powershell
.\.venv\Scripts\python -m pytest -q --timeout=25
.\.venv\Scripts\python -m ruff check .
```

The voice-flow tests drive the real WebSocket, controller, gate and stores. Only the model is scripted. They cover the happy path, corrections, writes without confirmation, hazards, long downtime, barge-in, reconnect, session cap, a model outage, failed messages, out-of-stock parts and latency measurement. API tests cover login, join links, approvals, setup, document upload and metrics.

The browser audio (mic capture, playback, barge-in flush) is not covered by automated tests. Test it on a real phone.

## Measured results

Retrieval eval (`python -m app.cli eval`), offline `hash` embedder on the synthetic corpus:

| Measure | Result |
|---------|--------|
| Correct source in top 5 for 20 Tanglish queries | 18 / 20 |
| Off-topic queries correctly refused | 3 / 4 |

These numbers flatter the system: the queries and the corpus were written together, and the embedder only matches shared words. The result with the real embedder and real documents is **not measured yet**. Time to first audio, cost per session and noise-test accuracy are also not measured yet.

## Known limitations

- **Gemini Live has not been tested against the real service.** The configuration validates against the SDK, but no real call has been made. Run `scripts/live_smoke.py` first.
- **The Docker image, `infra/` scripts and Cloud Build pipeline have not been run.** They are written to the current `gcloud` documentation but expect small fixes on first use.
- **Browser audio has not been tried on a real phone.** Mic capture, playback, barge-in and wake lock need a check on Android Chrome and iOS Safari. iOS needs HTTPS for the microphone (Cloud Run provides it).
- **One instance only.** The live console and call resume keep state in memory, so the deploy pins `--max-instances=1`. Scaling out needs the event bus moved to Firestore or Pub/Sub.
- **Firestore and real WhatsApp sending are untested.** WhatsApp business messages need approved templates (`work_order_alert`, `supervisor_alert`).
- **Hazard detection errs on the side of false alarms.** A missed hazard is worse than a false one.
- **Loud rooms weaken the voice-confirmation evidence.** The gate also requires a read-back that was fully spoken and the model's reported words, which are logged for audit.

## Safety note

This is decision support, not a safety system. A supervisor owns every escalation. Do not rely on it for lock-out/tag-out or any life-safety function.
