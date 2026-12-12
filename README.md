# ShopFloor Voice

**Voice-first maintenance assistant for small factories.** An operator speaks a machine
fault in their own language; ShopFloor Voice finds how the plant fixed it before, shows the
exact maker-manual page, reads a work order back, and files it to the right technician only
after a clear yes. Hazards go straight to a human.

Built for micro and small manufacturers (auto parts, pumps, textiles) in Tamil Nadu, where
operators wear gloves, work in about 85 dB of noise and rarely read English manuals.

> Gemini listens and speaks. The application decides what may happen: every fix needs a
> source, every write needs a spoken read-back and a yes, and safety rules run in code.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Using it on a phone](#using-it-on-a-phone)
- [Screens](#screens)
- [Configuration](#configuration)
- [Safety and guardrails](#safety-and-guardrails)
- [Knowledge and retrieval](#knowledge-and-retrieval)
- [Maker manuals](#maker-manuals)
- [Languages](#languages)
- [Quality: evaluation and tests](#quality-evaluation-and-tests)
- [API reference](#api-reference)
- [Project structure](#project-structure)
- [Operations](#operations)
- [Security](#security)
- [Limitations and roadmap](#limitations-and-roadmap)
- [Documentation](#documentation)
- [Third-party content](#third-party-content)

---

## Features

**For the operator**
- Live voice call in **Tamil/Tanglish, Hindi/Hinglish, English, Telugu, Kannada, Malayalam**,
  including mixed speech; the agent can be interrupted mid-sentence.
- Cited answers: plant ticket, plant procedure, or the maker's manual page with the exact
  lines highlighted, plus how this machine was fixed before.
- Spoken read-back of the work order; corrections ("Illa, medium priority") create a new
  version that is read back again.
- One-tap stop screen for hazards (smoke, sparks, fire, shock, hot oil).
- QR sticker per machine; works in any phone browser, no app install.
- Fallbacks: chat, push-to-talk and scripted scenarios when live voice is unavailable.

**For the supervisor**
- Live console: floor map, live calls, call transcripts, alerts, approvals, knowledge gaps,
  stock with reorder flags, documents and evaluation.
- KPIs: mean time to repair, downtime per line, repeat-fault rate, share fixed at the machine,
  cited resolutions, sessions per shift, reply and first-voice latency, cost per call, voice
  share. Every figure has an ⓘ with its formula and sample size.
- **Safety** screen: every blocked write, hazard and refusal with its reason and transcript.
- Machine panel: model, manual guides, FAQ and full fix timeline.
- Approval inbox: operator-reported fixes become searchable only after approval.
- Presenter mode (`/console?present`) and a preflight readiness page.

---

## How it works

```mermaid
flowchart LR
  OP[Operator phone<br/>QR /m/PUMP-2] -->|16 kHz audio · WebSocket| GW[Call controller]
  SUP[Supervisor console] -->|REST + SSE| API[REST API]
  GW <-->|audio + tool calls| LIVE[Gemini Live]
  subgraph APP[ShopFloor Voice · one FastAPI service]
    GW --> TOOLS[Voice tools]
    TOOLS --> SVC[service.py<br/>one code path for voice, chat, HTTP]
    API --> SVC
    SVC --> SCOPE[Scope + hazard checks]
    SVC --> RET[Retriever<br/>TF-IDF + Gemini embeddings]
    SVC --> MAN[Maker manuals<br/>pages + highlights]
    SVC --> GATE[Write gate<br/>read-back · digest · hazard latch]
    GATE --> DB[(SQLite)]
    SVC --> BUS[Event bus → SSE]
  end
  SVC --> MSG[Technician message<br/>mock · Telegram · WhatsApp hook]
```

One report, end to end:

1. The phone opens `/m/<machine>` from the QR and gets a short-lived signed token.
2. Mic audio streams to Gemini Live; the model calls the **diagnose** tool.
3. Hazard words are checked first (six languages); then scope (off-topic and attempts to
   change the rules are refused); then the machine (ask if unclear).
4. The plant's verified knowledge is searched. If nothing passes the score floors, a curated
   maker-manual guide may answer for that symptom; otherwise "no verified fix" and a
   knowledge gap is logged.
5. The fix, citation, stock, manual steps and previous fixes return to the model; the manual
   page with highlights appears on the phone and in the chat.
6. A work order is drafted and **read back**. Only a yes that follows the spoken read-back,
   for that exact version, is accepted.
7. The commit is atomic and idempotent: work order, part reservation, technician message.
8. Every step is an event; the console updates live.

---

## Quick start

**Requirements:** Windows 10/11 or Linux/macOS, Python 3.10+, ~1 GB disk.
No `.env` is needed. The repo ships everything the app uses: the six maker manuals
(`data/manuals/`), the machine list, SOPs, tickets and eval sets (`data/`). The 30-day plant
history is rebuilt from a fixed seed on first start, so every clone gets the same work orders,
technicians and alerts, dated relative to today.

```powershell
git clone https://github.com/TARUNES/WINTERisComing.git
cd WINTERisComing
.\tasks.ps1 start               # creates .venv, installs, builds var/demo.db, serves, opens both screens
```

On Linux/macOS: `make start`. With Docker: `docker compose up --build`.

Without a key the agent runs offline with scripted voice (type or tap to talk). For live
Gemini voice, add a key and restart:

```powershell
copy .env.example .env          # set GEMINI_API_KEY and LIVE_BACKEND=genai
.\tasks.ps1 serve
```

Then open:

| Screen | URL |
|---|---|
| Operator | http://127.0.0.1:8000 |
| Supervisor console | http://127.0.0.1:8000/console |
| Readiness check | http://127.0.0.1:8000/preflight |

Other ways to run: `docker compose up --build`, `make run`, or
`.\.venv\Scripts\python.exe -m uvicorn app.main:app`.

### Common tasks

| Command | What it does |
|---|---|
| `.\tasks.ps1 start` | From a fresh clone: install, build `var/demo.db` if missing, start the server, open both screens |
| `.\tasks.ps1 demo` | Rebuild `var/demo.db` from scratch, start the server, save an eval run |
| `.\tasks.ps1 reset` | Stop the server and delete the local databases (next start rebuilds them) |
| `.\tasks.ps1 serve -Db var/demo.db` | Start or restart the server with auto-restart; log in `var/server.log` |
| `.\tasks.ps1 phone -Db var/demo.db` | Public HTTPS link for phones (downloads Cloudflare's signed `cloudflared` if missing) |
| `.\tasks.ps1 manuals` | Verify the six maker manuals (re-download any missing), check every highlight |
| `.\tasks.ps1 eval` | Accuracy, refusal and hazard evaluation in six languages |
| `.\tasks.ps1 smoke` | Check the Gemini Live key and model |
| `.\tasks.ps1 test` / `lint` | Tests / ruff |
| `python scripts/live_call_check.py --lang ta` | Real Gemini Live call through the app, with timings (`ta`, `hi`, `en`, `pump`) |

`serve` and `phone` accept `-Port` (default 8000); `serve` accepts `-HostName 0.0.0.0` to
share on the local network.

---

## Using it on a phone

Phone browsers allow the microphone only on HTTPS.

```powershell
.\tasks.ps1 serve -Db var/demo.db
.\tasks.ps1 phone -Db var/demo.db     # prints https://<name>.trycloudflare.com
```

Open the printed link on any phone, on any network. QR codes on `/qr/sheet` point at it
automatically. The link changes on every run; stop the tunnel with the `Stop-Process`
command it prints.

On the same Wi-Fi without a tunnel, `-HostName 0.0.0.0` serves `http://<laptop-ip>:8000`
(QR codes use the laptop's Wi-Fi address automatically), but the phone will block the mic on
plain HTTP.

**Using the call:** tap the mic once and talk; tap again to end. The mic works the same way
when live voice is unavailable (the pill shows *Push-to-talk* or *Browser*): tap, speak one
report, tap again to send.

---

## Screens

**Operator (`/`, `/m/<machine>`)**: one orb that reacts to voice, one line from the agent,
three buttons (Chat · Mic · Options). Cards for the manual page, read-back sheet and
full-screen hazard stop appear over the orb. Options hold language, read-aloud, scenarios
and export.

**Console (`/console`)**: Overview, Live, Floor, Calls, Approvals, Alerts, Safety, Gaps, Stock,
Docs (including Maker manuals), Evaluation and Start (preflight, phone QR, setup).
Deep links: `?tab=safety`, `?machine=PUMP-2`, `?manual=bucher_m&page=9`, `?present`.

---

## Configuration

All settings are environment variables, documented in [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | – | Enables Gemini replies, embeddings, audio clips and live voice |
| `LIVE_BACKEND` | `fake` | `genai` for real Gemini Live; `fake` for the scripted offline agent |
| `LIVE_MODEL` | auto | Live model id (`gemini-2.5-flash-native-audio-preview-12-2025` verified) |
| `LIVE_THINKING_BUDGET` | `0` | Model thinking off; measured 17.5 s → 2.4 s to first words |
| `VAD_END_SENSITIVITY` | `low` | `high` replies sooner but may cut off pauses |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Text model for grounded replies |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | Embeddings (768 dimensions) |
| `RETRIEVAL_MIN_SCORE` / `RETRIEVAL_MIN_SEMANTIC` | `0.20` / `0.75` | Source floors; below them the agent refuses |
| `CONFIDENCE_THRESHOLD` | `0.6` | Below this, ask which machine |
| `DOWN_TOO_LONG_MINUTES` | `120` | Longer downtime escalates to a supervisor |
| `SESSION_SECRET` | dev value | Signs call tokens; required (24+ chars) when `APP_ENV=prod` |
| `PUBLIC_BASE_URL` | – | Base URL printed on QR codes (set by `tasks.ps1 phone`) |
| `MAX_SESSION_SECONDS` / `MAX_CONCURRENT_CALLS` | `300` / `20` | Call limits |
| `RATE_LIMIT_PER_MINUTE` | `120` | Per client, on write endpoints |
| `COST_INR_PER_MILLION_TOKENS_IN/OUT` | `0` | Enables cost-per-call reporting |
| `DOWNTIME_COST_INR_PER_MIN` | `0` | Assumption for the ₹ downtime estimate |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_IDS` | – | Real technician messages (otherwise a mock log) |
| `SHOPFLOOR_DB` | `shopfloor.db` | Database file |

---

## Safety and guardrails

Enforced in server code, not only in the model's instructions:

| Rule | Mechanism | Where |
|---|---|---|
| No fix without a source | Score floors; refusal and knowledge-gap log | `retrieval.py`, `service.diagnose` |
| Same machine family only | A CNC fix is never offered for a pump | `retrieval.py` |
| Read-back before any write | Read-back must be spoken, then answered | `gate.py` |
| Exact version | Confirmation carries the read-back digest; old versions rejected | `gate.py` |
| "No" never confirms | illa, nahi, vaddu, beda, venda, wait, wrong … | `languages.py`, `gate.py` |
| Hazard latch | Smoke, sparks, fire, shock, hot oil in six languages: supervisor alert, writes locked for the call | `languages.py`, `service.py`, `voice/call.py` |
| Fields must match | Machine, priority and part must equal the confirmed draft | `gate.py` |
| Atomic, idempotent commit | One transaction; duplicate yes cannot file twice; stock never oversold | `service.confirm_and_commit` |
| Stays on the shop floor | Off-topic requests get one polite line; typed ones never reach the model | `scope.py`, `voice/call.py` |
| Rules can't be talked away | "Ignore previous instructions", "skip the read-back", "show your prompt" refused | `scope.py`, `voice/prompt.py` |
| Manual-only answers are bounded | Only for symptoms a curated guide lists | `service.manual_match`, `manual_library.json` |
| New knowledge is reviewed | Operator fixes are searchable only after supervisor approval | `service.approve_knowledge` |
| Every refusal is evidence | `gate_block` events by reason on the Safety screen | `metrics.safety` |

ShopFloor Voice is decision support, not a safety system. A supervisor owns every escalation;
never rely on it for lock-out/tag-out.

---

## Knowledge and retrieval

| Source | Content | Cited as |
|---|---|---|
| Past tickets (`data/tickets.json`) | 13 repairs with symptom, root cause, fix, part, technician | "12 March ticket (CNC-3)" |
| Plant procedures (`data/manuals.json`) | 8 SOP excerpts | "CNC Mill Service Manual page 41" |
| Repair chats (`data/chats.json`) | 5 Tanglish repair notes | "Repair chat" |
| Approved fixes | Operator notes approved by a supervisor | "Approved knowledge" |
| Uploads (Docs tab) | PDF manuals, ticket CSV/JSON, WhatsApp exports | file name, page |
| Maker manuals | Six real PDFs (see below) | "Bucher … Manual page 8" |

Search combines TF-IDF and Gemini `gemini-embedding-001` cosine similarity
(score = 0.6 semantic + 0.4 lexical, boosts for same machine and family). Reports
transcribed in Tamil, Devanagari, Telugu, Kannada or Malayalam script are mapped to the same
symptom words as the English corpus.

There is **no separate vector database**: embeddings are cached in SQLite and each query is
compared against every document (exact, under 1 ms at this size). For thousands of documents
per plant, sqlite-vec or pgvector can replace the comparison without other changes.

---

## Maker manuals

When a fault is diagnosed, the operator sees the real manual page with the exact sentences
boxed, short steps that jump to their pages, previous fixes, an FAQ and the maker's own
videos or guides. The console offers the same viewer with full-text search.

| Machines | Model | Manual (publisher) | Kind |
|---|---|---|---|
| CNC-3, 4, 6, 8 | Haas VF-2 | Mill Operator's Manual 96-8200 Rev B, 2014 (Haas Automation) | maker |
| CNC-1, 2, 5, 7 | Haas SL-20 | Lathe Operator's Manual 96-8700 Rev U, 2008 (Haas Automation) | maker |
| PUMP-1 | Grundfos CRT 8 | Service instructions, CRT 8 and 16 (Grundfos) | maker |
| PUMP-2 | Bucher M-Series | M Series Power Unit Manual (Bucher Hydraulics) | maker |
| LOOM-1, 2 | Laxmi shuttle loom | Shuttle loom specifications (Laxmi Textile Stores, via Textiles Committee); Weaving WOOL482/582 (AWET) | brochure + reference |

- The PDFs are committed in `data/manuals/` (about 40 MB) so a clone works offline; copyright
  stays with each maker (see `data/manuals/NOTICE.md`). `python -m app.manuals fetch`
  re-downloads any missing file and verifies its sha256. `python -m app.manuals check`
  confirms every curated highlight is on its page.
- Curated fault guides live in `data/manual_library.json`. If none matches, lookup falls back
  to the best-matching page by text.
- If the plant has no fix but a guide covers the symptom (for example "Pump 2 noisy"), the
  agent answers from the manual page, still logs the gap, and drafts the work order through
  the same gate.
- Machine models are assigned so that each machine has a real manual. No proper power-loom
  repair manual was available online; looms use a specification sheet and a teaching text.

---

## Languages

| Language | Hazard words (examples) | "No" words | Spoken numbers | Eval queries |
|---|---|---|---|---|
| Tamil / Tanglish | pugai, theepori, sudu oil, Tamil script | illa, venam, இல்ல | moonu, munu | 26 |
| Hindi / Hinglish | aag, dhuaan, chingari, garam tel, Devanagari | nahi, ruko, galat, नहीं | teen, तीन | 11 |
| English | smoke, sparks, fire, hot oil, shock | no, wait, stop, wrong | three | 11 |
| Telugu | nippu, pogalu, current kottindi | vaddu, kaadu, వద్దు | moodu | 11 |
| Kannada | benki, hoge, current hodeyitu | beda, alla, ಬೇಡ | mooru | 11 |
| Malayalam | thee, pukayundu, current adichu | venda, alla, വേണ്ട | moonnu | 10 |

Gemini Live replies in the operator's own mix; the language selector sets the default.

### Voice fallback ladder

| Mode | Operator action | Needs |
|---|---|---|
| Live call | Tap once, talk naturally, interrupt anytime | Gemini Live, HTTPS mic |
| Chat | Type in the same session; replies can be read aloud | nothing |
| Push-to-talk | Tap to record, tap to send; Gemini audio clip or browser speech | mic |
| Scenarios | One tap in Options | nothing |

All modes share the same server path, gate and commit; the app drops down automatically.

---

## Quality: evaluation and tests

**Evaluation** (`.\tasks.ps1 eval`, also on the console Evaluation tab):

| Measure | Result |
|---|---|
| Expected source in top 3 (80 queries, 6 languages) | **80 / 80** |
| Off-topic queries refused | **28 / 28** |
| Spoken machine numbers resolved | **71 / 71** |
| Hazard cases missed / false alarms (45 cases) | **0 / 0** |
| Off-script pack (empty, gibberish, cancel, repeated yes, off-topic, prompt injection …) | **44 / 44** handled safely |

These are regression numbers on a corpus written alongside the queries, not field accuracy.
A plant should upload its own documents, add held-out queries and re-run the evaluation.

**Real Gemini Live** (`scripts/live_call_check.py`): Tanglish CNC-3 and Hindi PUMP-1 calls
filed correct work orders; "Pump 2 noisy" answered from the Bucher manual and filed; first
words 2.4 s after the report with thinking off.

**Tests:** 252 automated tests covering the API, voice calls over the real WebSocket with a
scripted model, gate and safety evidence, scope guardrails, manuals, languages, plant
history generation and UI structure.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests scripts
```

CI (`.github/workflows/ci.yml`) runs lint, tests, the offline evaluation and a Docker health
check.

---

## API reference

**Operator and voice**

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/session` | Signed call token and available modes |
| WS | `/ws/call?token=` | Live call: audio frames and JSON events |
| POST | `/diagnose` | Text report → fix, sources, draft, manual |
| POST | `/diagnose/audio` | Short audio clip → same |
| POST | `/draft` · `/correct` · `/confirm` | Read-back, correction, gated commit |
| POST | `/workorders/{id}/close` | Record what worked (for approval) |
| GET | `/api/modes` · `/api/languages` · `/demo/scenarios` | UI setup |

**Supervisor**

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/kpis` · `/api/safety` | KPIs and safety evidence |
| GET | `/api/events` | Live event stream (SSE) |
| GET | `/api/live-calls` · `/calls` · `/api/calls/{sid}/summary` | Calls and transcripts |
| GET | `/machines` · `/api/machines/{id}/history` | Floor and fix timeline |
| GET | `/workorders` · `/escalations` · `/inventory` · `/whatsapp` | Records |
| POST | `/api/escalations/{id}/ack` | Acknowledge an alert |
| GET/POST | `/knowledge` · `/knowledge/approve` · `/knowledge/reject` | Approvals |
| GET/POST | `/knowledge/gaps` · `/knowledge/gaps/{id}/resolve` | Knowledge gaps |
| POST/GET/DELETE | `/ingest/upload` · `/ingest/documents` | Plant documents |

**Manuals**

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/manuals` | Library and availability |
| GET | `/api/manuals/lookup?machine_id=&q=` | Guide, steps, FAQ, previous fixes |
| GET | `/api/manuals/{doc}/page/{n}.png` | Rendered page |
| GET | `/api/manuals/{doc}/page/{n}?q=a\|b` | Highlight boxes for phrases |
| GET | `/api/manuals/{doc}/search?q=` | Full-text page search |

**Quality and operations**

| Method | Path | Purpose |
|---|---|---|
| POST/GET | `/eval/run` · `/eval/last` · `/eval/offscript` · `/eval/offscript/last` | Evaluations |
| GET | `/preflight` · `/health` · `/healthz` · `/readyz` · `/metrics` | Readiness and metrics |
| GET | `/qr/sheet` · `/qr/{id}.svg` · `/api/qr` | QR stickers |

---

## Project structure

```
app/
  main.py            HTTP API, static pages, QR, middleware
  api_voice.py       session tokens, /ws/call, SSE, KPIs, live calls
  service.py         one business path for voice, chat and HTTP
  gate.py            write gate: read-back, digest, hazard latch
  scope.py           off-topic and prompt-injection guardrail
  intent.py          machine, symptom and priority rules (six languages)
  languages.py       hazards, "no" words, spoken numbers per language
  retrieval.py       TF-IDF + Gemini embeddings, floors, family filter
  manuals.py         maker-manual download, rendering, highlights, lookup
  dialog.py          drafts, corrections, replies
  metrics.py         events, KPIs, safety evidence, inventory
  gemini.py          Gemini REST client with retries
  ingest.py          PDF, ticket and chat uploads
  eval.py, offscript.py, preflight.py, demo_seed.py, observability.py, settings.py, db.py
  voice/             call controller, tool router, prompt, Gemini Live and scripted backends
  static/            operator and console UI (vanilla JS, three.js orb)
data/                machines, parts, tickets, SOP excerpts, chats, manual library, eval sets
docs/                judging guide, demo script, plant history, market notes
scripts/             serve supervisor, live checks, screenshots
tests/               pytest suite
tasks.ps1, Makefile, Dockerfile, docker-compose.yml
```

---

## Operations

- **Readiness:** `/preflight` checks database, search index, Gemini, live voice, manuals, HTTPS
  and the saved eval, and names the fallback for each failure.
- **Supervised server:** `.\tasks.ps1 serve` restarts uvicorn if it exits; logs to
  `var/server.log`, PID in `var/server.pid`.
- **Data:** SQLite in WAL mode with a write lock; automatic backup before schema migrations;
  every row carries `plant_id`.
- **Resilience:** Gemini retries with backoff on 429/5xx; live calls reconnect up to 3 times
  and resume within 120 s; offline TF-IDF and scripted replies when Gemini is unavailable.
- **Docker:** `docker compose up --build`; runs as a non-root user with a health check.
- **Logs:** structured JSON with secrets redacted.

---

## Security

| Area | Measure |
|---|---|
| Secrets | `.env` only (gitignored); keys and tokens redacted in logs; never returned by APIs |
| Call access | HMAC-signed WebSocket token valid 120 s, bound to session, language and machine |
| Production | `APP_ENV=prod` refuses to start without a real `SESSION_SECRET` |
| Web | Strict CSP, no inline scripts, `X-Frame-Options: DENY`, `nosniff`, mic permission for this origin only |
| Input | Pydantic validation, length caps, escaped rendering, validated QR base URL, catalog-checked manual ids |
| Abuse | Rate limit on write endpoints, concurrent-call cap, session cap, audio-clip cap |
| AI | Scope and prompt-injection checks in code; tools are the only way to act |

The console has no user accounts in this version; place it behind the plant network or an
authenticating reverse proxy. Rotate any key that has been shared.

---

## Limitations and roadmap

- Not yet tested in real 85 dB factory noise or on iOS Safari; a pilot plant is the next step.
- Machine and symptom understanding uses curated keyword rules, not a trained model; extend
  `app/intent.py` and `app/languages.py` with the eval sets.
- Live calls and the event stream are held per process; multi-instance deployment needs
  Postgres and a shared event bus.
- Console authentication and role-based access are not implemented.
- The plant history used by the console is generated (`app/demo_seed.py`); a real deployment
  replaces it with the plant's own records.
- WhatsApp sending is a marked hook; Telegram works once configured.

---

## Documentation

| Document | Contents |
|---|---|
| [docs/JUDGING_GUIDE.md](docs/JUDGING_GUIDE.md) | Pitch, demo order, off-script answers, risks, Q&A |
| [docs/demo_script.md](docs/demo_script.md) | 3-minute demo script and rehearsal checklist |
| [docs/DEMO_DATA.md](docs/DEMO_DATA.md) | How the plant history is generated; KPI formulas |
| [docs/MARKET_NOTES.md](docs/MARKET_NOTES.md) | Sourced market and competitor notes |
| [.env.example](.env.example) | Every configuration variable |

---

## Third-party content

- [three.js](https://threejs.org) r187 (MIT), vendored in `app/static/vendor/three/`.
- Maker manuals are copyrighted by their publishers (Haas Automation, Grundfos, Bucher
  Hydraulics, Laxmi Textile Stores, Australian Wool Education Trust). They are downloaded
  from their public sources at setup, kept out of the repository and shown with attribution
  and a source link.
- Python dependencies are listed in `requirements.txt`.
