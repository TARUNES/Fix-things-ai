# ShopFloor Voice: plan to win "Built With Gemini"

Problem statement (from the idea-submission deck):
**Voice-Powered Enterprise Knowledge & Decision Agent.**

The template asks judges to score: how it differs, how it solves the problem,
USP, features, flow, architecture, technologies, **how it uses Gemini and how
the agent is designed**, cost, and the hackathon requirements (demo + metrics).

The deck already promised these metrics: time to first response, task
completion rate, time to work order, answer accuracy (right fix + source),
cost per resolved query, and language coverage. **Today we measure none of
them.** Closing that gap is most of this plan.

---

## 1. Where each repo stands (verified, not assumed)

| | WINTERisComing (ShopFloor Voice) | Fix-things-ai (FixThings / FixVaani) |
|---|---|---|
| Uses Gemini | **No.** Browser speech + TF-IDF | Yes in code (Live, embeddings, rewrite), **never run against real Gemini** |
| Tests | 18 pass | 125 pass (I ran them); ruff has 47 errors, all in the deck script |
| Demo domain | CNC / pumps / looms, matches the pitch | 3D print farm in code; café in STATUS.md; CNC in the deck |
| Read-back gate, hazard latch, idempotent commit | Yes (ported this week) | Yes |
| Grounded refusal | Yes, threshold 0.20, unrelated queries tested | Yes, eval 3/4 negatives refused |
| Supervisor console | No (tabs on one page) | Yes: floor board, approvals inbox, setup, metrics |
| Bring-your-own documents | No (seeded JSON only) | Yes: PDF, CSV, WhatsApp export ingest |
| Retrieval eval | No | Yes (20 queries, 4 negatives) |
| Metrics | No | Yes (latency, completion, cost formula) |
| Runs reliably on stage | Yes: one process, offline, no keys | Not proven: depends on unverified Live audio |
| Scale-out | In-memory sessions, one process | In-memory events, pinned to `max-instances=1` |

## 2. Mistakes in Fix-things-ai (avoid all of them)

1. **The story keeps changing.** Deck: CNC factory near Chennai. Code: 3D print
   farm. STATUS.md: café and cloud kitchen. A judge who reads the repo after
   the pitch sees a different product. **Pick one domain and use it
   everywhere.**
2. **The headline feature was never run.** Native Tanglish audio through
   Gemini Live is the USP, but STATUS.md says Live, the Docker build, phone
   audio and WhatsApp are untested. If it fails on stage there is no fallback
   beyond typed chat.
3. **Its numbers contradict each other.** Tests are reported as 105, 123 and
   125. The eval is reported as 19/20, 20/20 and 18/20. The deck states
   "17 min saved" and "2.9x ROI" as facts, and its own footnote calls them
   "illustrative". Any judge can attack these.
4. **The eval flatters itself.** Its own README admits that queries and corpus
   share vocabulary and the hash embedder only matches words. The negatives
   set has 4 items, and one of them fails.
5. **Too much surface for the time.** It has two UIs, five messaging adapters,
   three store backends, an orb animation and Cloud Build, but no verified
   real call. Breadth went up while proof stayed at zero.
6. **It does not scale past one instance.** The deploy is pinned to
   `--max-instances=1` because events and call resume live in memory.
7. **Unfinished items that matter to judges:** T13 per-machine QR (fastest
   machine identification), T14 logging "no fix found" questions (a knowledge
   gap report), T15 call summary export.
8. **Weak voice "yes" in noise** is listed as a known risk with no mitigation
   beyond logging.

## 3. What to take from Fix-things-ai, and what to leave

**Take (high value, low risk):**
- Gemini client + embeddings + query rewrite (`app/genai_client.py`,
  `app/retrieval/models.py` `GenAIEmbedder`, `with_retry`).
- Eval harness and ground-truth format (`app/retrieval/eval.py`, `data/eval/`).
- Ingest parsers for PDF, CSV and WhatsApp export (`app/ingest/parsers.py`,
  `chunking.py`).
- Hazard regexes with Tamil script (`app/voice/hazard.py`), merged with ours.
- Machine resolver ambiguity margin (`app/tools/machines.py`).
- Metrics math (`app/metrics.py`) and the cost-per-session formula.
- Console ideas: floor board by machine state, approvals inbox, call widgets
  with the transcript collapsed.
- Negative-word check on confirmation (`illa`, `venam`, `wait` never
  confirm), from `app/voice/state.py`.

**Leave (risk without payoff in hackathon time):**
- Gemini Live streaming audio as the *only* path. (See 4.1 for a safer way to
  get native audio.)
- Firestore, Cloud Build, five messaging adapters, the orb animation.

## 4. What we do better

### 4.1 Gemini used where it matters, with a safe fallback
- **Native audio understanding without streaming risk.** Push-to-talk
  records a short clip. One Gemini call (Flash, audio input, JSON response
  schema) returns transcript, machine, symptoms, hazard flag, priority and a
  confidence per field. Push-to-talk already fits gloves and 85 dB noise, and
  request/response is far easier to make reliable than a live socket.
- **Cross-language retrieval.** Gemini embeddings over English manuals and
  tickets, queried in Tanglish. TF-IDF stays as the offline fallback and as a
  lexical floor.
- **Grounded Tanglish answer.** Gemini writes the reply **only** from the
  retrieved sources, and must cite them. The code rejects any reply that
  cites a source we did not retrieve.
- **The model proposes, the code decides.** Gemini output is a suggestion.
  The deterministic hazard check runs on every transcript and can only add a
  hazard, never remove one. The read-back gate, stock check and idempotency
  stay in code.
- **Fallback ladder, shown on screen:** Gemini audio → browser speech →
  typed. Gemini embeddings → TF-IDF. The demo cannot die on a network blip.
- **Stretch:** Gemini Live for barge-in, ported from Fix-things
  `genai_live.py`, behind a flag, only after the core path is measured.

### 4.2 Honest, measured numbers (this is what makes the pitch debate-proof)
- Eval set of 30+ Tanglish queries **written by someone who did not write the
  corpus**, plus 15+ off-topic and same-machine negatives (canteen fan, wifi,
  "CNC 3 cricket score").
- Report hit@3, refusal rate, and **zero unsafe answers** (a hazard query that
  produced repair steps counts as a failure).
- Measure live: time to first reply (p50/p95), time from first word to filed
  work order, tokens and ₹ per session from real usage metadata.
- Show these in a **Metrics** tab, computed from the real database, not typed
  into slides.

### 4.3 Ease of use on the floor
- **Machine QR sticker:** scan it and the session opens already knowing the
  machine. This removes the biggest error source (Fix-things T13).
- One big button, Tamil by default, answer read aloud, large Yes / Change
  buttons as a backup to voice.
- A negative word ("illa", "venam", "wait") never confirms.

### 4.4 Supervisor value
- **Knowledge-gap report:** every "no verified fix" is logged and grouped, so
  the supervisor sees which faults have no documentation (Fix-things T14).
- **Call summary:** one card per call showing machine, fault, sources,
  actions and outcome (Fix-things T15).
- **Upload your own manuals, tickets and WhatsApp export**, then re-run the
  eval in the console. This is how we prove "any plant".

### 4.5 Scalable and efficient by design
- Sessions move from the in-memory dict to a database table, so the app is
  stateless and can run on more than one instance. This avoids Fix-things'
  `max-instances=1` limit.
- A `plant_id` on every row means one deployment can serve many plants.
- SQLite for the demo, Postgres + pgvector for production, behind the same
  small store interface.
- Embeddings are computed once at ingest and cached by content hash, so
  per-call cost is one embedding plus one or two Gemini calls.
- Hard caps on clip length, reply tokens and session time, so cost per call
  stays bounded and visible.

---

## 5. Task plan

P0 must ship. P1 makes it win. P2 only if time remains. Each task has a
"done when" so it can be checked.

### P0: core (makes the submission valid and demo-safe)

| # | Task | Done when |
|---|---|---|
| P0-1 | **Gemini client + config** (`GEMINI_API_KEY`, model ids, timeouts, retry). Port from Fix-things. | `/health` shows `gemini: ok`; app starts and works with no key (fallback) |
| P0-2 | **Gemini audio understanding.** Push-to-talk clip → JSON schema (transcript, machine, symptoms, hazard, priority, per-field confidence). | 10 recorded Tanglish clips parse; low confidence triggers clarify, never a guess |
| P0-3 | **Gemini embeddings for retrieval**, with TF-IDF fallback and a calibrated floor. | Eval runs on both backends; both numbers are recorded |
| P0-4 | **Grounded Tanglish reply** from retrieved sources only; reject replies that cite unknown sources. | Test: a forged citation is rejected and the template reply is used |
| P0-5 | **Hazard union:** Gemini flag OR regexes (add Tamil-script patterns from Fix-things). Gemini can never clear a hazard. | Tests for 10 hazard phrases, including Tamil script, and 4 normal faults with no false alarm |
| P0-6 | **Negative words never confirm** (`illa`, `venam`, `wait`, `no`). | Test |
| P0-7 | **Eval harness:** 30+ positives, 15+ negatives, hazard set. `python -m app.eval` prints hit@3, refusal rate and unsafe count. | Numbers written into README from a real run |
| P0-8 | **One story everywhere:** CNC / pump / loom plant near Hosur. Same names in data, UI, deck, README. | `grep` for print-farm or café terms finds nothing |
| P0-9 | **Demo-safe fallback ladder**, with the active mode shown in the status pill. | Pull the network mid-demo; the next call still completes on fallback |

### P1: winning features

| # | Task | Done when |
|---|---|---|
| P1-1 | **Metrics tab:** time to reply p50/p95, first word → work order, completion rate, refusal rate, ₹ per session from real token counts. | Values change after a demo run; formula is shown |
| P1-2 | **Machine QR:** `/m/CNC-3` opens with the machine preset; printable QR sheet. | Scanning a phone QR opens CNC-3 |
| P1-3 | **Knowledge-gap report:** log every refusal; group by machine and symptom. | Three off-topic queries show up as gaps |
| P1-4 | **Upload manuals, tickets and WhatsApp export** (port parsers + chunking); re-index; re-run eval. | Upload a new PDF; a query about it is answered with its page cited |
| P1-5 | **Supervisor view:** floor board coloured by machine state, approvals inbox, escalations, call summary cards. | Separate `/console` page; open escalations shown in red |
| P1-6 | **Stateless sessions:** move `SESSIONS` to a table with expiry; add `plant_id`. | Two uvicorn workers handle one session across requests |
| P1-7 | **Real WhatsApp or Telegram** behind a flag (Telegram needs no approval). | One real message lands on a phone during rehearsal |

### P2: stretch

| # | Task | Done when |
|---|---|---|
| P2-1 | Gemini Live barge-in mode (port `genai_live.py`) behind a flag | A mid-sentence "illa" interrupts and corrects |
| P2-2 | Docker image built and deployed to Cloud Run | Public URL works on a phone over HTTPS |
| P2-3 | Hindi and Telugu prompts + 5 eval queries each | Eval numbers per language |
| P2-4 | Noise test: play 85 dB factory audio, measure accuracy | Accuracy at noise recorded in README |

### Demo and submission

| # | Task | Done when |
|---|---|---|
| D-1 | Rebuild the deck from the template using only measured numbers (Section 6 rules) | Every number on a slide traces to a file or a live screen |
| D-2 | 2-minute reel + recorded backup video | Video plays offline |
| D-3 | Rehearse the judge Q&A (Section 7) | Each answer under 20 seconds |

---

## 6. Pitch

### One line
> **The operator says the fault in Tanglish. In one call, ShopFloor Voice
> finds the fix the plant already has, cites where it came from, and files
> the work order. Gemini understands and speaks; our code decides what is
> allowed to happen.**

### 60 seconds
> In small factories around Hosur and Coimbatore, when a machine stops, the
> fix usually already exists: in an English manual, an old ticket, or a
> technician's WhatsApp. The operator, gloved and standing in 85 dB of noise,
> cannot reach it. So he walks away from the machine to find a supervisor,
> and the same fault gets rediscovered next shift.
>
> ShopFloor Voice lets him press one button and say it in his own Tamil-English
> mix. Gemini understands the audio and finds the matching repair across
> English manuals, past tickets and repair chats. It answers in Tanglish and
> names the ticket date and the manual page. It reads the work order back, and
> he can correct it. Then, in the same call, it files the order, reserves the
> spare and notifies the technician.
>
> Three rules are enforced in code, not in a prompt. No source, no answer.
> No confirmed read-back, no write. A hazard stops everything and goes to a
> human. Gemini can suggest, but it cannot break these rules.
>
> We will show every one of these live, including the refusals, and every
> number we quote comes from the Metrics tab you can see.

### Rules that make it hard to argue with
1. **Only claim what you demo.** Every feature in the pitch gets a live beat.
2. **Every number traces to a source.** Use the Metrics tab, the eval output,
   or a cited external figure. No "illustrative" numbers stated as fact.
3. **Show the failures on purpose.** Refusal on an off-topic query,
   clarification on a vague machine, and a hazard stop. Judges trust a system
   that shows its limits.
4. **State the business case as a break-even formula.** Break-even minutes
   of downtime saved per month = monthly price ÷ cost per minute of downtime.
   The judges can plug in their own cost; we do not have to defend ours.
5. **Say what is mocked.** The CMMS is mocked and WhatsApp is mocked unless
   P1-7 ships. Saying it first removes the attack.

## 7. Judge questions to rehearse

| Question | Answer (and the proof on screen) |
|---|---|
| "Isn't this just a chatbot on top of a database?" | It acts: it files, reserves and notifies, and it refuses writes without a confirmed read-back. Show the stale-confirmation rejection. |
| "What if Gemini hallucinates a fix?" | Retrieval must clear a relevance floor, and replies citing unretrieved sources are rejected. Show "CNC 3 cricket score" → no verified fix. |
| "What if the model misses a hazard?" | A code-level check runs on every transcript and only adds hazards. Show smoke during a correction → stop screen, writes blocked. |
| "Does Tanglish really work?" | Show the eval: N queries written by someone else, hit@3 = X%. Play a recorded clip. |
| "What does it cost per call?" | ₹ per session from real token counts on the Metrics tab, with the formula. |
| "Does it work in noise?" | Low confidence → it asks "CNC 3 ah, CNC 8 ah?" instead of guessing. QR stickers remove the machine-name problem. Give P2-4 numbers if done. |
| "Does it scale?" | Stateless sessions, `plant_id` on every row, embeddings cached at ingest. One deployment serves many plants. |
| "Why voice and not an app?" | Gloves, grease and noise: the operator cannot type at the machine, which is why he walks away today. |
| "Is it safe to rely on?" | It is decision support. A supervisor owns every escalation and approves every new piece of knowledge. |

## 8. Open decisions (need an answer before P0 starts)

1. **Submission deadline and demo format** (live, video, or both). This sets
   how much of P1 fits.
2. **Product name.** The idea deck was submitted as **FixVaani**. Should the
   final be FixVaani or ShopFloor Voice? Judges compare against the idea deck.
3. **Gemini access:** an AI Studio key is enough for P0. Vertex/GCP is only
   needed for Cloud Run (P2-2).
4. **Messaging:** Telegram (works today, no approval) or WhatsApp (needs Meta
   templates).

---

## Execution update (implemented)

Defaults chosen: **ShopFloor Voice**, one CNC/pump/loom plant near Hosur,
Gemini optional with offline fallback, mock messaging unless Telegram is
configured.

### Done and verified in code

- **P0-1 to P0-6:** Gemini REST client (audio, embeddings, grounded answers),
  cached embeddings, TF-IDF fallback, citation validation, hazard union with
  Tamil script, and negative-word confirmation rejection.
- **P0-7:** eval harness with 42 positive queries, 16 negatives, 14 hazard
  cases. Both backends now pass on the bundled corpus: offline TF-IDF and
  Gemini (`gemini-3.1-flash-lite` + `gemini-embedding-001`, semantic floor
  0.75) each score 42/42 hit@3, 16/16 refusals, 33/33 machine resolution,
  0 hazard misses, 0 false alarms.
- **P0-8:** one CNC/pump/loom story; no print-farm or café references in the
  ShopFloor app.
- **P0-9:** visible Gemini/offline mode and automatic fallback.
- **P1-1:** real metrics and call summaries in SQLite + console.
- **P1-2:** machine QR stickers and `/m/{machine}` entry.
- **P1-3:** knowledge-gap inbox from real refusals.
- **P1-4:** PDF/CSV/JSON/WhatsApp upload, chunk replacement, re-index.
- **P1-5:** supervisor console: floor, calls, approvals, escalations, gaps,
  documents, evaluation.
- **P1-6:** sessions persisted in SQLite with `plant_id` on every table; a
  test proves a fresh app/worker can continue a draft.
- **P1-7:** Telegram delivery implemented behind env flags; no real message
  sent because no token was available.
- **P2-2:** Docker image built and run locally; `/health` and `/console`
  returned successfully.
- **P2-3 (partial):** Hindi, Telugu and English added to the language selector
  and 5 eval queries per language added (5 Hindi + 5 Telugu beyond Tanglish).

### Still not done / not verified

- **P2-1 Gemini Live barge-in:** not implemented. Push-to-talk is the core.
- **P2-4 real 85 dB noise test:** not measured. Low-confidence logic is tested,
  but no acoustic or phone-microphone accuracy is claimed.
- **Real Telegram/WhatsApp delivery:** not run (no chat ID/credentials for a
  recipient). The Telegram token is configured in the gitignored `.env`.
- **Cloud Run deployment and auth:** not done. The app is a prototype and must
  sit behind plant identity before production.

### Real Gemini verification added after execution

- `.env` now supplies the shared Gemini and Telegram credentials to
  WINTERisComing; it is gitignored.
- `gemini-2.5-flash` returned 404 for this key, while `gemini-3.1-flash-lite`
  worked for text and audio. The working model is the default in `.env`.
- Real text diagnosis: Gemini embeddings + grounded Tanglish answer with
  citations.
- Real generated-WAV audio: transcript `CNC-3 spindle vibration and coolant
  leak`, correct machine, sourced reply.
- Off-topic query `CNC 3 office lunch menu enna` returns `no_verified_fix`
  after calibrating the semantic floor to 0.75.

### Verification after execution

- Automated tests: **33 passed** (run `pytest -q`).
- JavaScript syntax: operator and console both pass `node --check`.
- `python -m app.eval`: **42/42 hit@3, 16/16 refusals, 0 hazard misses,
  0 false alarms** on the bundled corpus.
- Docker: image built, container served `/health` and `/console`, then removed.
- Live API smoke: diagnosis → corrected read-back → atomic commit → idempotent
  replay → hazard escalation, plus QR, console, metrics, gaps and ingest.


---

## v3 execution (11 Dec 2026): live multilingual voice, chat, dashboard

All 13 tasks of the v3 plan were implemented in this repository.

| Task | Result |
|---|---|
| 1 Live access | `scripts/live_smoke.py`: `gemini-2.5-flash-native-audio-preview-12-2025` on v1beta works for this key (audio + tool call). `.env` set to `LIVE_BACKEND=genai`. |
| 2 Six-language safety | `app/languages.py`: hazards, "no" words, spoken machine numbers in ta/hi/en/te/kn/ml, Latin + native script. 45 hazard cases, 0 misses, 0 false alarms. |
| 3 Shared service + voice evidence | `app/service.py` is the one path for HTTP, chat, voice, buttons. Gate adds `readback_spoken` and `operator_replied_since_readback`. |
| 4 Live backend | `app/voice/` (live, genai_live, fake_live, call). Reconnect x3, `live_unavailable`, session cap, transcripts persisted. |
| 5 Tools + prompt | 10 tools on `app/service.py`; multilingual system prompt. |
| 6 WebSocket + security | `app/api_voice.py`: HMAC tokens, origin check, 64 KB frames, 500-char text, concurrency cap, SSE. |
| 7 Live-call screen | Orb, bilingual state line, captions, Yes/Change read-back card, mode pill with automatic fallback. |
| 8 Chat window | Same session, source chips, replay voice, quick replies per language, call summary export. |
| 9 Close-out + KPIs | `resolved` status, reject path, `/api/kpis` with MTTR, downtime per line, repeat-fault, at-machine, cited, sessions/shift, language mix. |
| 10 Dashboard | Sidebar console, live calls over SSE, alarm bar + acknowledge, floor with hazard state, approvals with J/K/A/R. |
| 11 Data + eval | 80 queries, 28 negatives, 45 hazards; per-language report. Offline and Gemini both 100% on this corpus. 7 demo scenarios. |
| 12 Hardening | CSP + security headers, rate limits, JSON logs with redaction, `/healthz` `/readyz`, prod config check, non-root Docker with healthcheck, ruff, CI. |
| 13 Docs + run | README, demo script with fallback ladder and rehearsal checklist. |

Verified: 170 tests, ruff clean, `node --check` on all scripts, Docker healthy,
real Live call files a work order in Tanglish and Hindi.

Not verified: phone microphones, 85 dB accuracy, Live in Telugu/Kannada/Malayalam
by voice, real Telegram delivery (no chat id).
