# What to say to FixThings (3D-print-farm demo)

Type these in the operator chat, or tap the **mic** and say them. Keep the supervisor console
(`/console/`, local passcode `fixthings`) open in a second window to watch calls, sources,
stock, work orders and escalations live.

For a timed stage presentation, use [HACKATHON_DEMO.md](HACKATHON_DEMO.md).

## The demo data

| Data | Included |
|---|---|
| 12 machines | FDM Printers A1–A6 · FDM XL 1–2 · Resin Printers 1–2 · Filament Dryers 1–2 |
| 7 technicians | Arjun · Meera · Sanjay · Nithya · Vikram · Zubin · Farah |
| 14 spare-part lines | Nozzles, belts, PEI sheets, PTFE tubes, thermistors, FEP film, resin vats and more |
| Repair history | 72 tickets, 40 repair-chat threads and 3 synthetic manuals |
| Deliberately out of stock | 6K mono LCD (`LCD-6K`) — exercises the no-stock path |

Everything is synthetic and must not be used as real maintenance instructions.

## 1. Main story: find, read back, correct, file

| You say | What should happen |
|---|---|
| `Printer A1 la nozzle block aagudhu, under extrusion, clicking sound` | Resolves Printer A1; cites the **12 March ticket** and **FDM Printer manual page 7**; reads back a medium-priority work order with the 0.4mm nozzle |
| `illa, high priority` | Changes priority and reads the order back again. Nothing is filed yet |
| `aamaam` | Files the work order, reserves the nozzle, notifies the technician and returns the WO number |

The **Yes** and **Change** buttons on the read-back do the same as speaking.

## 2. It never guesses which machine

| You say | What should happen |
|---|---|
| `printer la problem` | Asks which printer instead of guessing |
| `FDM XL 1 la layer shift aagudhu` | Resolves the large-format machine by its spoken alias |

## 3. It says when it does not know

| You say | What should happen |
|---|---|
| `Printer A1 la wifi password login screen` | Says there is **no verified fix** and offers the supervisor — it does not invent one |

## 4. Safety: hazards go to a human at once

| You say | What should happen |
|---|---|
| `Printer A3 la spark varudhu, smoke varudhu` | The operator screen turns red, an escalation opens, and writes are blocked |

Other hazard words: `smoke`, `fire`, `spark`, `burning smell`, `electric shock`, `hot oil`.

## 5. Stock, status and history

| You say | What should happen |
|---|---|
| `Resin Printer 1 la LCD dead pixel irukku, exposure uneven` | Finds the LCD fault and exercises the out-of-stock path |
| `Printer A2 status enna?` | Running / open job / down, who is assigned, and the last repair |
| `Printer A1 service history sollunga` | The last few repairs, kept short |
| `enna machines irukku?` | A short list, plus how many more machines exist |

## 6. Learning loop

After a work order is created, send:

```text
close WO-1000 nozzle maathi cold pull pannom
```

Use the real WO id shown on screen. In **Console → Approvals**, edit the note if needed and
approve it. It is then indexed as a supervisor-approved note for future retrieval.

## More faults to try

| Machine | Say |
|---|---|
| Printer A5 | `first layer ottala, print detach aagudhu` |
| Printer A6 | `layer shift aagudhu, belt loose pola` |
| Printer A4 | `extruder click pannudhu, filament grind aagudhu` |
| Resin Printer 2 | `FEP cloudy aagudhu, print stick aagudhu` |
| Filament Dryer 2 | `dryer heat aagala, filament wet ah irukku` |

## If something goes wrong

- **The assistant does not answer:** check the red bar on the console for the AI connection error.
- **Voice is unreliable:** use typed chat. It uses the same tools, sources, read-back gate and hazard rules.
- **The technician message fails:** add the technician's Telegram chat id under **Console → Setup → Technicians**.
- **The fake local model misses a phrase:** use the exact wording above, or configure Gemini for free-form wording.
