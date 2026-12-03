# FixThings

A voice agent for factory machine operators. The operator describes a fault in Tamil-English mix (Tanglish). The agent finds the likely fix in past tickets, repair chats and manuals, reads the work order back, and after a spoken "yes" files it, reserves the spare part and messages the technician. Hazards go straight to a human supervisor.

> **Project status:** the backend is built and tested against a scripted stand-in for the model. The operator screen, supervisor console UI, Docker image and deploy scripts are **not built yet**. See [STATUS.md](STATUS.md) for what is done, what is pending and what is unverified.

## What it does

1. **Understands the machine.** "CNC 3", "seeyen moonu" and "CNC-3" all resolve to the same machine. If it is unclear ("CNC 3 or CNC 8?"), the agent asks and never guesses.
2. **Finds a grounded fix.** It searches manuals, tickets and repair chats and names every source it uses ("12 March ticket", "CNC manual page 41"). If nothing is relevant enough, it says there is no verified fix and offers the supervisor.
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

Requires Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"

# Run the tests
.\.venv\Scripts\python -m pytest -q --timeout=25

# Load the demo data and check retrieval quality
.\.venv\Scripts\python -m app.cli ingest
.\.venv\Scripts\python -m app.cli eval

# Start the server with demo data and the scripted stand-in model
$env:AUTO_SEED_DEMO = "true"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8080
```

Check it is running at `http://localhost:8080/healthz`.

In local mode the scripted stand-in replaces the model (`LIVE_BACKEND=fake`). It is a rule-based demo agent, not a language model. It exists so the full flow (gate, tools, hazards) can be exercised without credentials.

Local defaults: supervisor passcode `fixthings`, operators need no join link. **Never use these in production.** Production mode refuses to start with them.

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
| Machines, technicians, inventory | CSV import through the admin API (list fields use `;`) |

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
data/                Synthetic demo corpus, seed data, eval set, generator
tests/               Unit and end-to-end tests
```

`web/` (operator screen and supervisor console) is planned and not yet in the repo.

## Testing

```powershell
.\.venv\Scripts\python -m pytest -q --timeout=25
.\.venv\Scripts\python -m ruff check .
```

The voice-flow tests drive the real WebSocket, controller, gate and stores. Only the model is scripted. They cover the happy path, corrections, writes without confirmation, hazards, long downtime, barge-in and latency measurement.

## Measured results

Retrieval eval (`python -m app.cli eval`), offline `hash` embedder on the synthetic corpus:

| Measure | Result |
|---------|--------|
| Correct source in top 5 for 20 Tanglish queries | 19 / 20 |
| Off-topic queries correctly refused | 3 / 4 |

These numbers flatter the system: the queries and the corpus were written together, and the embedder only matches shared words. The result with the real embedder and real documents is **not measured yet**. Time to first audio, cost per session and noise-test accuracy are also not measured yet.

## Known limitations

- **Gemini Live has not been tested against the real service.** The configuration validates against the SDK, but no real call has been made.
- **The live console shows calls handled by one instance only.** Run a single instance until the event bus is moved to Firestore.
- **Firestore and real WhatsApp sending are untested.** WhatsApp business messages need approved templates (`work_order_alert`, `supervisor_alert`).
- **Hazard detection errs on the side of false alarms.** A missed hazard is worse than a false one.
- **Loud rooms weaken the voice-confirmation evidence.** The gate also requires a read-back that was fully spoken and the model's reported words, which are logged for audit.

## Safety note

This is decision support, not a safety system. A supervisor owns every escalation. Do not rely on it for lock-out/tag-out or any life-safety function.
