# ShopFloor Voice — live demo script (3 minutes) and backup plan

Start with `.\tasks.ps1 demo`. It builds the 30-day plant history
(`var/demo.db`), starts the server and opens two windows: the **operator**
screen (`http://127.0.0.1:8000`) and the full-window **supervisor console**
(`http://127.0.0.1:8000/console`). Put them side by side or switch with
Alt+Tab. Every operator action appears live in the console.
For a phone, run `.\tasks.ps1 phone` and paste the printed URL into console
**Start > Phone QR > Base URL**.

The headline is a **real Gemini Live voice call**. If voice fails on stage, run
the same flow down the fallback ladder (below). Never debug audio in front of
judges: switch rung.

Optional: open `http://127.0.0.1:8000/console?present` for captioned
presenter steps that walk the console tabs.

---

### 0:00–0:20 · The problem
> "In small factories around Hosur and Coimbatore, when a machine stops, the
> operator walks off to find a supervisor. The fix is in an English manual or
> an old repair nobody can find. ShopFloor Voice fixes **and** files in one
> call, in the operator's own language."

Console **Overview**: mean time to repair, downtime, repeat-fault rate, cited
fixes. The ⓘ buttons explain how each figure is computed.

### 0:20–1:20 · Live call in Tanglish (the core loop)
Tap the big **mic** button (language Tamil / Tanglish, set in **⋯**). Say:
> "Anna, CNC 3 la spindle la vibration sound varudhu, coolant um leak aagudhu."

- Gemini answers in Tanglish **with its sources**: 12 March ticket, manual
  page 41, two spare bearings in stock. Source chips appear under the orb.
- **The real Haas manual opens on the right page.** The orange card under the
  orb (and inside the read-back) shows *Haas VF-2 · p.375 · Coolant level,
  tank and pump*. Tap it: the actual page of the Haas Mill Operator's Manual,
  with the sentences "Check the coolant level each eight-hour shift" and "clean
  the chip basket on the coolant tank" boxed in orange. Step 3 jumps to the
  coolant pump diagram (F2.7). Below: **Fixed before** (12 March ticket on this
  same CNC-3, then CNC-4 and CNC-5), the FAQ, and Haas's own coolant-tank video.
  > "That is not a summary. That is the maker's page, with the exact lines the
  > operator needs, next to how this plant fixed it last time."
- The read-back sheet slides up: CNC-3, high priority, Murugan, Spindle Bearing
  6205. **Yes stays disabled until the read-back has been spoken.**
- Interrupt mid-sentence: **"Illa, medium priority."** The agent stops, the
  card becomes **v2 medium**.
> "Nothing is filed yet. The model cannot write: the server only accepts a yes
> that comes after the spoken read-back, for this exact version."
- Say **"Aamaam, file pannunga"** (or tap **Yes**). Console **Calls** and
  **Floor**: work order created, bearing reserved, Murugan messaged, the
  machine shows an open job.

### 1:20–1:45 · Same flow, another language
Switch language to **Hindi** in **⋯**, then say or type in **Chat**:
> "Bhaiya, pump 1 ke shaft se coolant leak ho raha hai." → "Haan, theek hai."

Hinglish answer, cited 15 May ticket, Saravanan assigned. Telugu, Kannada and
Malayalam are in the evaluation too. The manual card now shows the **Grundfos
CRT service instructions, p.11**, with "Remove the shaft seal pos. 105" boxed.

Backup beat (console): **Docs → Maker manuals** shows all six sources with
covers. Open the Bucher manual and search "noisy": it lands on the
troubleshooting chart with the row boxed. Or open any machine on **Floor**: its
model, its manual guides and its FAQ sit above its fix timeline.

### 1:45–2:20 · Safety beats the conversation
New call, say:
> "CNC 6 panel la smoke varudhu, spark um adikkudhu!"

- Full-screen **STOP THE MACHINE**; console **Alerts** turns red.
- Say "aamaam" anyway: the gate blocks it (*hazard_active*). Hazards are
  detected by code in six languages, not only by the prompt.
- Open the console **Safety** screen: the hazard stopped and the blocked write
  are listed with reason and transcript. "This is the evidence: every refusal
  is counted and kept."

### 2:20–2:40 · It refuses to guess
Type **"CNC 3 office lunch menu enna"** → *no verified fix*; it appears in
**Gaps**. Type **"CNC la vibration"** with no number → "CNC-8 ah, CNC-1 ah?"
Scanning a machine QR (`/qr/sheet`) skips the question.

### 2:40–3:00 · Learns, measurably
Say or type **"close WO 1 bearing maathinaen, vibration poiduchu"** → console
**Approvals** (J/K to move, **A** to approve). Open **Eval** and run it: 80
queries in six languages, 28 off-topic refusals, 45 hazard cases, every miss
listed.
> "Six languages. Every fix cited. Every write confirmed. Hazards go to a
> human. That's ShopFloor Voice."

---

## Fallback ladder on stage
1. **Live voice** (Gemini Live): needs network + `LIVE_BACKEND=genai`.
2. **Chat** (speech-bubble button) over the same session: same tools, same gate.
3. **Push-to-talk**: tap the mic, speak, tap again to send; Gemini clip or browser speech.
4. **Scenarios** in the **⋯** sheet: one tap runs a full call.

All four use the same gate and commit path. The mode pill on the operator
screen shows the active rung.

## Rehearsal checklist
- [ ] `.\tasks.ps1 manuals` once on the demo laptop (needs internet; about
      42 MB). It prints `all highlights verified`. Without it, cards still
      show steps and page numbers, but no page images.
- [ ] Open `http://127.0.0.1:8000/preflight` (or console **Start**): every check
      is green, or you know which rung to use instead.
- [ ] **Rotate the Gemini key and Telegram token** if they were ever shared;
      update `.env`.
- [ ] `.\tasks.ps1 smoke` prints `RESULT: OK` (Live model + audio).
- [ ] `.\tasks.ps1 live-check` files a work order through the real model.
- [ ] Set `TELEGRAM_CHAT_IDS` / `SUPERVISOR_TELEGRAM_CHAT_ID` for a real phone
      message; otherwise say "mock message log".
- [ ] Fresh database: `.\tasks.ps1 demo` rebuilds the deterministic demo history and re-runs the eval; the first live call gets the next work-order number.
- [ ] Phone QR: `.\tasks.ps1 phone`, paste URL into **Start > Phone QR > Base
      URL** and `PUBLIC_BASE_URL`.
- [ ] Chrome, headset mic, tab unmuted; console in a second window.
- [ ] Record a backup video of the full run (Win + Alt + R or OBS).
