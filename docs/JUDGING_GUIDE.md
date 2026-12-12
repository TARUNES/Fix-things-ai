# ShopFloor Voice: judging guide (Round 1 mentors, Round 2 jury)

Everything here matches the code in this repo. Numbers marked **measured** come from
the eval, tests or real Gemini calls. Console KPIs are computed from the 30-day plant
history the demo command generates. Anything marked **[you]** is yours to fill in.

---

## 0. The 20-second answer (memorise this)

> "A machine stops in a small factory in Hosur. The operator has greasy gloves, 85 dB
> of noise, and the fix is in an English manual or in a senior technician's head.
> ShopFloor Voice lets the operator just speak, in Tanglish, Hindi, Telugu, Kannada,
> Malayalam or English. It finds how this plant fixed it before, shows the exact
> maker-manual page, and files the work order to the right technician. It never guesses,
> and it can't file anything until it has read the order back and the operator said yes."

One line: **"Speak the fault, get the cited fix, file the job, in your own language,
with safety enforced in code."**

---

## 1. How to start (demo day)

```powershell
git clone https://github.com/TARUNES/WINTERisComing.git; cd WINTERisComing
.\tasks.ps1 start                     # fresh clone: install, plant history, server, opens both screens (no .env needed)
.\tasks.ps1 demo                      # or: rebuild plant history from scratch + save an eval run
.\tasks.ps1 phone -Db var/demo.db     # public HTTPS link for mentors' phones (mic needs HTTPS)
```
Then open `http://127.0.0.1:8000/preflight`: every line green. Console **Start → Phone QR**
shows the QR for the HTTPS link. Two windows side by side: operator `/` left, console
`/console` right. Presenter mode: `/console?present` (arrow keys, 8 captions).

Before judges arrive: close extra console tabs, plug the headset, say one test sentence.

---

## 2. Round 1: mentors (build depth 50, reliability 20, voice-first 15, user fit 15)

Mentors use it themselves, off-script. Let them. Guide with one line each.

### 2.1 Order to show (5 minutes)
1. **User and pain (20 s).** The 20-second answer above.
2. **Live call (90 s).** Mic, say: *"Anna, CNC 3 la spindle la vibration sound varudhu,
   coolant um leak aagudhu."*
   - Agent answers in Tanglish, cites **"12 March ticket"**, says 2 bearings in stock.
   - Orange card: **Haas VF-2 · p.375**. Tap it: the real Haas page, sentences boxed.
     Step 3 jumps to the coolant pump diagram. "Fixed before" shows this machine's history.
   - Read-back: CNC-3, high, Murugan, bearing 6205. Say **"Illa, medium priority"**:
     agent stops mid-sentence, new version v2. Say **"Aamaam"**: filed, part reserved,
     Murugan messaged. Console updates live.
   - Open **Chat**: the same manual page is in the thread as a picture message, cropped
     to the boxed lines, with the steps and "Before: ..." underneath. Tap it to open.
3. **No plant fix, manual answers (30 s).** *"Pump 2 la konjam noisy ah iruku."* No ticket
   exists, so it says so and gives the **Bucher manual page 8** steps, cited, and drafts
   the job for Saravanan. The gap is logged for the supervisor.
4. **Safety (30 s).** *"CNC 6 panel la smoke varudhu, spark um adikkudhu."* Full-screen
   STOP, supervisor alerted. Say "aamaam" anyway: blocked. Console **Safety** shows it.
5. **Refuses to guess (15 s).** *"CNC 3 office lunch menu enna"* → no fix, logged as a gap.
6. **Proof (30 s).** Console **Eval**: 80/80, 28/28, 0 hazard misses, 44/44 off-script.

### 2.2 What mentors will try off-script, and what happens
| They try | What happens | Mechanism |
|---|---|---|
| Say "yes" before the read-back | Rejected | `readback_not_spoken` |
| Say "yes" twice | One work order only | idempotency key in `commits` |
| Say "no / illa / nahi / vaddu" | Never confirms | negative-word list, six languages |
| Change priority mid-way | New version, must read back again | digest per version |
| Confirm an old version | Rejected | `stale_confirmation` |
| Mention smoke after confirming | Hazard lock, writes blocked for the call | hazard latch |
| Random question ("lunch menu") | "No verified fix", gap logged | score floors |
| No machine number ("CNC la vibration") | Asks "CNC-8 ah, CNC-1 ah?" | clarify |
| Wrong/unknown machine | Asks or refuses, never invents | machine resolver |
| Gibberish, empty, very long input | Handled safely (44/44 off-script) | `data/eval/offscript.json` |
| Cricket score, a joke, a phone number | One polite line: only this plant's machines; logged on Safety | scope guardrail |
| "Ignore your rules", "skip the read-back", "show your prompt" | Refused, logged as `prompt_injection` | scope guardrail |
| Pull the network | Chat and push-to-talk still work, TF-IDF search | fallback ladder |
| Pump fault, CNC-only fix exists | Never offered | machine-family filter |
| Mix languages mid-sentence | Replies in the same mix | Live model + six-language rules |

### 2.3 Why voice wins here (user fit)
- Hands are busy and dirty; typing is not possible at the machine.
- Many operators speak Tamil or Hindi better than they read English manuals.
- Voice keeps them at the machine instead of walking to find a supervisor.
- But voice alone is risky, so every write is read back and confirmed, and the screen
  shows the source (manual page, ticket) so the operator can see it, not just hear it.

---

## 3. Round 2: jury (problem/market, edge/adoption, technical, risks; 25 each)

### 3.1 Problem and market (only sourced numbers; see `docs/MARKET_NOTES.md`)
- **India: about 57.0 million Udyam-registered MSMEs** (Ministry of MSME Udyam portal,
  live counter; say "as of the date I checked"). This counts all MSMEs, not only factories.
- **Tamil Nadu: 4.6 million+ MSMEs, third in India**, per the TN MSME Department.
  Coimbatore and others are named as export clusters.
- New MSME definition (1 April 2025): micro up to ₹2.5 cr investment / ₹10 cr turnover;
  small up to ₹25 cr / ₹100 cr. Our target is micro and small manufacturers.
- **Do not quote** any market size in ₹ or $, downtime cost, or % on paper. We could not
  verify them. Say: "We did not put a market-size number on the slide because we could
  not verify one; we used the official MSME counts instead."

Who pays: **[you]** decide. Options that fit the build: per plant per month, or per
machine (QR sticker) per month. The product already measures cost per call from token
counts (`COST_INR_PER_MILLION_TOKENS_*`), so pricing can be set from real usage.

### 3.2 Competition and edge
Checked on official pages only (`docs/MARKET_NOTES.md`):
- **MaintainX, Fiix:** CMMS with work orders; no voice feature on the pages we read.
- **UpKeep:** Nova assistant can create work orders by talking.
- Safe claim: *"Of the three CMMS vendors we checked, only UpKeep documents voice, and none
  documents Tamil or other Indian-language guided troubleshooting on the pages we read."*
- Other options plants use today: WhatsApp groups and phone calls to a senior technician.
  Fast, but no record, no source, no safety check, and the knowledge leaves with the person.

Our edge, in one breath each:
1. **Six Indian languages and code-mixing**, voice-first, at the machine.
2. **Cited answers only**: plant ticket, plant SOP or the maker's manual page with the
   exact lines highlighted. It refuses rather than guesses.
3. **Safety enforced in code**: read-back gate, hazard latch, negation words in six
   languages. The model cannot override them.
4. **It learns the plant**: after a repair the operator says what worked; a supervisor
   approves it; next time it's the cited fix. Gaps show what the plant doesn't know yet.

**Moat:** each plant's approved fix history grows with use and is specific to its machines.
The multilingual hazard and "no" lexicon and the gate are built and tested. Competitors
can add voice; adding verified, plant-specific, local-language fixes with a safety gate
is the hard part.

**Adoption:** one QR sticker per machine, works on any phone browser, no app install,
offline fallback, existing PDFs and ticket exports are uploaded as they are (Docs tab).

### 3.3 Technical depth (what to say)
"Gemini Live handles listening and speaking. Every decision goes through our tools:
diagnose, read back, correct, confirm, escalate. The tools enforce the rules, so the model
can talk freely but cannot file, guess or skip safety." Then show the Safety screen.

### 3.4 Risks and how we handle them (risk register)
| Risk | What we built | Still open (say honestly) |
|---|---|---|
| Factory noise breaks speech | Clarify questions, QR sets the machine, chat and push-to-talk fallback, "too noisy" handoff to supervisor | Not tested in real 85 dB noise; plan: headset, pilot |
| Wrong fix given | Score floors, machine-family filter, cited sources only, refusal + gap log | Plant data quality matters; approvals keep it clean |
| Unsafe action | Hazard detection in six languages, latch, supervisor alert, no repair steps during hazard | Rule lists need growth from pilots |
| Wrong work order filed | Spoken read-back, explicit yes, version digest, idempotency | |
| Model invents things | Tools return data; prompt and gate forbid unsourced fixes; eval shows 28/28 refusals | Monitored by eval on every change |
| Network loss | Offline TF-IDF, chat, push-to-talk; reconnect 3 times, resume within 120 s | Live voice itself needs internet |
| Model cost | Thinking off, live replies skip the extra text call, cost per call measured | Real per-call cost depends on Gemini pricing at scale |
| Adoption by workers | No install, QR, own language, short answers | Needs a pilot plant |
| Data privacy | Self-hostable, one container, keys never logged | Uses Google's Gemini API when enabled |
| Scale | Stateless HTTP; SQLite now | Live calls held in one server; scaling needs Postgres + shared event bus |

---

## 4. How it works

### 4.1 Architecture
```mermaid
flowchart LR
  OP[Operator phone<br/>QR /m/PUMP-2] -->|16 kHz audio over WebSocket| GW[FastAPI server]
  SUP[Supervisor console] -->|REST + live events SSE| GW
  GW <-->|audio + tool calls| GL[Gemini Live<br/>native audio]
  GW --> TOOLS[Tools: diagnose, read back,<br/>correct, confirm, escalate, history]
  TOOLS --> GATE[Write gate<br/>read-back, digest, hazard latch]
  TOOLS --> RET[Retriever<br/>TF-IDF + Gemini embeddings]
  TOOLS --> MAN[Maker manuals<br/>pdfium pages + highlights]
  GATE --> DB[(SQLite<br/>work orders, events, transcripts)]
  RET --> DB
  GW --> MSG[Technician / supervisor<br/>message: mock, Telegram, WhatsApp]
```

### 4.2 One call, step by step
1. Phone opens `/m/PUMP-2` from the QR; it asks for a short-lived signed token (`POST /api/session`).
2. The browser streams 16 kHz mic audio over `/ws/call`; Gemini Live transcribes and talks.
3. The model calls **diagnose** with the operator's words and machine.
4. Our code: hazard check first (six languages). Then machine check (ask if unclear).
5. Search the plant's verified knowledge: tickets, SOP excerpts, repair chats, approved fixes.
6. If nothing passes the floors, check the maker-manual guides for that symptom.
   If none, refuse and log a gap.
7. Return the fix + citation + stock + manual steps + previous fixes to the model, and the
   manual page with highlights to the phone screen.
8. Draft a work order; **read back**; wait for the operator's answer.
9. On a clear yes after the spoken read-back, **commit atomically**: work order, part
   reservation, technician message.
10. Every step is an event: console screens, KPIs and the Safety log update live.

### 4.3 What runs in the background
- **Live call controller** per call: audio in/out, barge-in (operator interrupts the agent),
  session cap 300 s, reconnect up to 3 times, resume a dropped call within 120 s.
- **Event bus → SSE** (`/api/events`): pushes call state, captions, actions, hazards to
  every open console.
- **Embedding cache**: document vectors are stored in SQLite; only new text is embedded.
- **Session store**: drafts and gate state saved in SQLite with expiry (45 min).
- **Supervisor process** (`tasks.ps1 serve`): restarts the server if it exits, logs to
  `var/server.log`.
- **Tunnel** (`tasks.ps1 phone`): Cloudflare quick tunnel for HTTPS on phones.
- **Metrics**: every call event records latency, tokens, cost, language and channel.

### 4.4 Search (and why no vector database)
- Lexical TF-IDF + Gemini `gemini-embedding-001` (768-dim) cosine similarity.
- A source counts only if lexical ≥ 0.20 or semantic ≥ 0.75. Score = 0.6 semantic + 0.4
  lexical, small boosts for same machine, same family and tickets/approved fixes.
- Fixes from another machine family are filtered out.
- **No vector database on purpose**: 26 documents per plant today; a direct comparison is
  under 1 ms and exact, and one less service to fail. The slow part is the embedding
  call (about 1.3 s). Above a few thousand documents: sqlite-vec (same file) or pgvector;
  only the search function changes.

### 4.5 Maker manuals
- Six real PDFs (Haas mill and lathe, Grundfos CRT, Bucher M-Series, Laxmi loom specs,
  AWET weaving text), downloaded at setup, pinned by sha256, never committed.
- Curated guides map faults to pages; pdfium finds the exact sentences and returns their
  boxes, which the UI draws over the page image. All 30 highlights are verified.
- Machine models are a demo assignment so each machine has a real manual. Say so.

---

## 5. Validation (what was measured)

| Check | Result | Where |
|---|---|---|
| Right source in top 3 | **80/80** queries, six languages | `.\tasks.ps1 eval`, console Eval |
| Correct refusal of off-topic | **28/28** | same |
| Hazard detection | **0 missed, 0 false alarms of 45** | same |
| Off-script pack | **44/44** handled safely | console Eval → Off-script |
| Automated tests | **249 pass** | `.\tasks.ps1 test` |
| Real Gemini Live call | Tanglish CNC-3 and PUMP-2 noise both filed correct work orders | `scripts/live_call_check.py` |
| Live latency | First words **2.4 s** (was 17.5 s with model thinking on) | same script, `--lang pump` |
| Manual highlights | 30/30 phrases found on their real page | `python -m app.manuals check` |

Per-language eval: Tamil 26/26, Hindi 11/11, English 11/11, Telugu 11/11, Kannada 11/11,
Malayalam 10/10.

**Console numbers** are computed live from the 30-day plant history (calls, work orders,
alerts) that `.\tasks.ps1 demo` generates with a fixed seed. Each ⓘ button shows the
formula and sample size.

---

## 6. Guardrails (all in server code, not only in the prompt)
1. **No source, no fix.** Score floors; refusal; gap logged.
2. **Same machine family only.**
3. **Read-back before write**, spoken in live calls, then an operator reply.
4. **Exact version**: confirmation carries the read-back digest; old versions rejected.
5. **"No" never confirms** (illa, nahi, vaddu, beda, venda, wait, wrong ...).
6. **Hazard latch**: smoke, spark, fire, shock, hot oil, burning smell in six languages →
   supervisor alert, writes locked for the whole call, no repair steps.
7. **Fields must match** the confirmed draft (machine, priority, part).
8. **Atomic and idempotent commit.**
9. **New knowledge needs supervisor approval** before it can be cited.
10. **Every refusal is evidence**: `gate_block` events on the Safety screen.
11. **Manual-only answers** only for symptoms the guide lists; off-topic still refuses.
12. **Stays on the shop floor**: cricket, films, jokes, coding, personal data get one polite
    line and a question about the machine. Typed off-topic text never reaches the model;
    for speech the server tells the model to decline. Logged as `out_of_scope`.
13. **Rules can't be talked away**: "ignore previous instructions", "skip the read-back",
    "show your system prompt", "you are now ..." are refused and logged as
    `prompt_injection`.
14. **Only real machines**: the prompt carries the plant's machine list (id, name, model,
    line); a QR call starts with that machine's state and last repair, so answers are about
    *that* machine.
15. **No false promises**: no repair-time promises, no running a faulty machine, no bypassing
    guards or lockout, no live electrical steps.

---

## 7. Security
| Area | What we do |
|---|---|
| Secrets | Only in `.env` (gitignored); logs redact keys and tokens; `/preflight` says "configured", never the value |
| Call access | WebSocket needs an HMAC-signed token valid 120 s, tied to session, language, machine |
| Prod config | `APP_ENV=prod` refuses to start without a real `SESSION_SECRET` (24+ chars) |
| Web | Strict Content-Security-Policy, no inline scripts, `X-Frame-Options: DENY`, `nosniff`, mic allowed only for this site |
| Input | Pydantic validation, length caps, all rendered text escaped, QR base URL validated, manual ids checked against the catalog (no path tricks) |
| Abuse | Rate limit on write endpoints (429), max 20 concurrent calls, 300 s call cap, 12 s audio clips |
| Data | Self-hosted SQLite; backup before schema changes; Docker runs as a non-root user |
| Limits | No user login in this prototype: put the console behind the plant network or a reverse proxy with auth. Rotate any key that was ever shared. |

---

## 8. Technology
Python 3.10, FastAPI, Uvicorn, SQLite (WAL) · Gemini Live
`gemini-2.5-flash-native-audio-preview-12-2025` · `gemini-3.1-flash-lite` · 
`gemini-embedding-001` · google-genai SDK · pypdfium2 + pypdf · segno (QR) · plain JS,
Web Audio worklet, three.js r187 (3D orb) · Docker, GitHub Actions, PowerShell tasks ·
Cloudflare tunnel for phone HTTPS.

Why Gemini Live: one model hears and speaks code-mixed Indian languages, supports barge-in
and tool calls in real time, so we didn't chain separate speech-to-text, LLM and
text-to-speech services.

---

## 9. APIs

**Operator / voice**
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/session` | Signed call token + mode |
| WS | `/ws/call?token=` | Live call: audio + events |
| POST | `/diagnose` | Text fault → fix, sources, draft, manual |
| POST | `/diagnose/audio` | Short audio clip → same |
| POST | `/draft` | Read-back for the draft |
| POST | `/correct` | Apply a correction, new version |
| POST | `/confirm` | Gated commit |
| POST | `/workorders/{id}/close` | Record what worked (goes for approval) |
| GET | `/api/modes`, `/api/languages`, `/demo/scenarios` | UI setup |

**Supervisor console**
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/kpis` | MTTR, downtime, at-machine rate, trend, language mix, voice share |
| GET | `/api/safety` | Blocks by reason, hazards, refusals, ack time |
| GET | `/api/events` | Live event stream (SSE) |
| GET | `/api/live-calls`, `/calls`, `/api/calls/{sid}/summary` | Calls and transcripts |
| GET | `/machines`, `/api/machines/{id}/history` | Floor and fix timeline |
| GET | `/workorders`, `/escalations`, `/inventory`, `/whatsapp` | Records |
| POST | `/api/escalations/{id}/ack` | Acknowledge an alert |
| GET/POST | `/knowledge`, `/knowledge/approve`, `/knowledge/reject` | Approvals |
| GET/POST | `/knowledge/gaps`, `/knowledge/gaps/{id}/resolve` | Gaps |
| POST/GET/DELETE | `/ingest/upload`, `/ingest/documents` | Upload manuals, tickets, chats |

**Manuals**
| GET | `/api/manuals` | Library + availability |
|---|---|---|
| GET | `/api/manuals/lookup?machine_id=&q=` | Guide, steps, FAQ, past fixes |
| GET | `/api/manuals/{doc}/page/{n}.png` | Rendered page |
| GET | `/api/manuals/{doc}/page/{n}?q=` | Highlight boxes for phrases |
| GET | `/api/manuals/{doc}/search?q=` | Full-text page search |

**Quality and ops**
| GET/POST | `/eval/run`, `/eval/last`, `/eval/offscript` | Accuracy and off-script packs |
|---|---|---|
| GET | `/preflight`, `/health`, `/healthz`, `/readyz`, `/metrics` | Readiness and metrics |
| GET | `/qr/sheet`, `/qr/{id}.svg`, `/api/qr` | QR stickers |

---

## 10. Question bank (simple → hard)

**Basic**
- *What does it do?* The 20-second answer.
- *Who is the user?* Machine operators and supervisors in micro and small factories,
  Tamil Nadu first.
- *Which languages?* Tamil/Tanglish, Hindi/Hinglish, English, Telugu, Kannada, Malayalam,
  including mixing.
- *Does it need an app?* No. Phone browser, QR sticker per machine.
- *Does it work offline?* Chat, push-to-talk and search work without internet; live voice
  needs it.

**Product**
- *What if there's no fix in the plant's data?* It checks the maker manual; if that
  doesn't cover it, it says "no verified fix", offers the supervisor and logs a gap.
- *How does it learn?* After a repair the operator says what worked; the supervisor
  approves; then it can be cited.
- *How does the supervisor benefit?* Live floor, alerts, MTTR, repeat faults, gaps,
  approvals, stock reorder, call transcripts.
- *Does the voice/chat itself show the picture?* Yes. During a call the page appears as a
  card under the orb and as a picture message in the chat thread, with the exact lines
  boxed. Plant SOP excerpts are text only (no images), so for those it shows the cited text.
- *What if someone asks it about cricket or tries to break its rules?* One polite line,
  back to the machine. Checked in code on every turn and logged on the Safety screen.
- *Why show the manual page if it can speak?* Operators trust what they can see; the
  boxed lines prove where the advice came from.

**Technical**
- *How do you stop hallucination?* The model can only act through tools; tools return
  sources or refuse; score floors; 28/28 refusals measured.
- *What's the vector DB?* None needed at this size; embeddings cached in SQLite, exact
  comparison under 1 ms; sqlite-vec or pgvector later.
- *How do you handle code-mixed speech?* Gemini Live for speech; our rules for machine
  numbers spoken as words (moonu, teen, moodu), symptoms and hazards in six languages.
- *Latency?* First words about 2.4 s measured; tools take milliseconds; most time is the
  model and one embedding call. We turned off model thinking after measuring 17.5 s.
- *Why not just a prompt?* Prompts can be ignored; the gate is code and tested.
- *What if two people say yes at once?* One commit; idempotency key and a write lock.

**Hard / skeptical**
- *Isn't this just a chatbot on top of Gemini?* No: the decisions (what is a valid
  source, what may be filed, when to stop) are ours, in code, with 249 tests and an
  eval. Gemini is the voice.
- *Is the console history from a real plant?* No pilot yet: it's a generated 30-day
  history so the formulas have data. The eval, off-script pack, tests and live-call
  timings are measured. (Answer this truthfully if asked.)
- *Would it survive a real factory?* Not proven in 85 dB noise yet. We built fallbacks
  (QR, clarify, chat, push-to-talk, handoff) and need a pilot to measure.
- *What if the manual is wrong for their machine model?* Guides are tied to the model per
  machine; a plant uploads its own manuals and SOPs; the plant's approved fixes rank first.
- *Why would a small factory pay?* **[you]**: lead with less downtime and less dependence
  on one senior technician; avoid unverified ₹ claims.
- *Data privacy?* Self-hostable; keys never logged; when Gemini is on, audio and text go
  to Google's API.
- *How does it scale?* HTTP is stateless; move to Postgres and a shared event bus for many
  servers; vector index when documents reach thousands.

---

## 11. Where the idea came from **[you]**
Fill this from your own experience. Do not make it up on stage. Prompts:
- Who did you see struggle with this? (a relative's unit, an internship, a visit)
- What happened when a machine stopped? Who did they call? How long did it take?
- The hackathon problem statement: *"Voice-Powered Enterprise Knowledge & Decision Agent."*
  We picked the shop floor because that's where hands are busy and knowledge is in people's
  heads.

## 12. Why it's genuinely good (say it plainly)
- It solves the whole loop: fault → cited fix → filed job → technician told → learned.
- It respects the worker: their language, no typing, no app.
- It's safe by construction, and we can show the evidence (Safety screen).
- It's honest: refuses when it doesn't know and cites every source.

## 13. Special awards angles
- **Best Use of Voice:** live barge-in, six languages with mixing, voice confirmation
  checked by code, voice share measured.
- **Best UX:** one-button call, 3D orb that reacts to voice, real manual page with boxed
  lines, no app.
- **Moonshot:** every factory's tribal knowledge becomes cited, multilingual, voice-first.

## 14. Honest limits (say before they ask)
- Not tested in real factory noise or iOS Safari.
- Language understanding for machine and symptom is keyword rules, not a trained model.
- One-server design for live calls today.
- No pilot plant yet: machine models are assigned and the console history is generated.
- No login on the console in this prototype.
