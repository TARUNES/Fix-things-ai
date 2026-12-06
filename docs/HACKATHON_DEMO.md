# FixThings — 4-minute hackathon demo

**One line:** A Tanglish voice copilot that does not just suggest a repair — it proves where the answer came from, gets a spoken yes, then files the work order, reserves the part and alerts the technician. Hazards bypass the AI and go straight to a human.

The seeded story is a **12-machine 3D-print farm** with 7 technicians, 14 spare-part lines, 72 past tickets, 40 repair-chat threads and 3 manuals. All of it is synthetic.

## Before the judges arrive

1. Start the app with `.\start.ps1` and hard-refresh both pages once so the new theme loads.
2. Open two windows side by side:
   - Operator: `http://localhost:8080/`
   - Supervisor console: `http://localhost:8080/console/` — local passcode `fixthings`.
3. In the console, open **Floor**. You should see 12 machines. Open **Setup → Machines / Spare parts / Manuals & history** to prove the data is editable and grounded.
4. If using the credential-free fake model, use the exact lines below. With real Gemini, natural wording also works.

> Work-order numbers start at WO-1000 on a fresh store. If you have rehearsed already, use the number shown on screen instead of assuming WO-1000.

## 0:00–0:25 — The problem

**Say:**

> “When a machine stops, the answer is usually buried in a PDF, an old ticket or somebody's WhatsApp. FixThings turns that scattered history into a safe action in under a minute — in the operator's own Tamil-English mix.”

Point at the floor board: live states, open jobs and technician ownership.

## 0:25–1:35 — Grounded diagnosis, correction, then action

In the operator window, type or say:

```text
Printer A1 la nozzle block aagudhu, under extrusion, clicking sound
```

**What the audience should see**

- The assistant resolves **Printer A1** rather than guessing.
- It cites the **12 March ticket** and **FDM Printer manual page 7** in the console's call detail.
- It reads back the machine, priority, technician and **0.4mm brass nozzle**.
- **Nothing has been filed yet.** This is the important beat: the write tools are still locked.

**Say:**

> “The model cannot just decide to write to the database. Our application gate requires a complete read-back, the operator's answer and a matching confirmation token.”

Correct the priority:

```text
illa, high priority
```

The read-back changes to **high** and starts a new confirmation. Now answer:

```text
aamaam
```

or tap **Yes**.

**What should happen**

- A work order is created.
- The nozzle is reserved.
- The technician notification is sent.
- The console shows the actions and the floor card changes state.

**Say:**

> “One confirmed call created the order, reserved stock and notified the technician — with an audit trail and idempotent retries.”

## 1:35–2:05 — It learns, but a supervisor stays in control

Use the work-order number shown on screen:

```text
close WO-1000 nozzle maathi cold pull pannom
```

Open **console → Approvals**. The repair note is waiting there. Edit it if useful, then click **Approve and add to knowledge**.

**Say:**

> “The agent can learn from the repair, but it cannot silently teach itself. A supervisor approves the note before it becomes searchable.”

## 2:05–2:40 — Safety beats the conversation

Refresh the operator page for a clean call and enter:

```text
Printer A3 la spark varudhu, smoke varudhu
```

**What should happen**

- The operator screen turns red: **Stop the machine**.
- An escalation ticket opens and the supervisor console shows the alert.
- Any pending read-back is void. A later “yes” cannot file a work order.

**Say:**

> “Hazard detection runs in application code, not only in a prompt. Even a compromised or confused model cannot turn a hazard into a normal repair workflow.”

## 2:40–3:15 — Two quick trust checks

Refresh for a clean call. First, remove the machine number:

```text
printer la problem
```

It asks which printer instead of guessing.

Then ask something outside the verified knowledge:

```text
Printer A1 la wifi password login screen
```

It says there is **no verified fix** and offers a supervisor rather than inventing one.

## 3:15–4:00 — Scale and close

Ask:

```text
enna machines irukku?
```

The answer is deliberately short: a few machines plus how many more exist. Then show **Setup** and mention that the same system works with another plant's machines, technicians, stock, manuals, tickets and chat exports.

**Close with:**

> “FixThings is not a maintenance chatbot with a database attached. It is an auditable action layer: grounded answers, confirmation before writes, human escalation for hazards, and supervisor-approved learning. The model talks; the application enforces the rules.”

## Backup faults (if the judges want another example)

| Say this | Shows |
|---|---|
| `Printer A5 la first layer ottala, print detach aagudhu` | Bed levelling / PEI sheet |
| `Printer A6 la layer shift aagudhu, print misalign aagudhu` | GT2 belt and pulley diagnosis |
| `Resin Printer 2 la FEP cloudy aagudhu, print stick aagudhu` | Resin-specific manual and nFEP stock |
| `Filament Dryer 2 heat aagala, filament wet ah irukku` | A different machine family |
| `Resin Printer 1 la LCD dead pixel irukku, exposure uneven` | The out-of-stock LCD path |

## If something goes wrong on stage

- **No response:** switch to typed chat; it uses the same tools and safety gate. The console alert bar shows AI connection failures.
- **Work-order number differs:** use the actual WO id shown after confirmation.
- **Voice is unreliable in the room:** use the exact typed lines and keep the console visible. Do not debug audio in front of the judges.
- **The floor has rehearsal jobs:** explain the state colours, or start from a fresh local store before presenting.
