# FixThings: build tasks (redesign + features)

Tracking the work from the "make it more useful + redesign" round. Each task is independent enough to review on its own. Tests must stay green (`.\tasks.ps1 test`).

## P1 - More useful agent (backend, testable now)

- [x] **T1 Lookup tools.** `list_machines` (short list, never the whole list), `machine_status` (open jobs, current fault, machine state), `service_history` (last repairs: when, what, who), `who_fixed` / contact (technician name + phone). New module `app/tools/lookups.py` + tests.
- [x] **T2 Wire tools into the agent.** Add declarations to `prompt.py`, handlers to `router.py`, and teach the scripted test model to use them. Emit `status`/`history` events to the screen and console.
- [x] **T3 Machine state.** Derive running / open-job / down from work orders; show it on the status board and in answers.

## P2 - Redesign (worker-first, sleek, Gemini/Claude style)

- [x] **T4 Operator screen = one chat surface.** Single thread, one mic button, voice as a mode inside chat. Big type, high contrast, one accent colour.
- [x] **T5 Speaker button.** Every agent reply has a speak button; plus an auto-speak toggle. Browser text-to-speech (Tamil/English voice).
- [x] **T6 Live detail panel.** During a call, show machine status, sources, stock and actions beside the short voice reply, so detail is visible without long speech.
- [x] **T7 Supervisor dashboard.** One view: live calls/chats, a machine-status board, and the metrics.
- [x] **T8 Admin dashboard.** Separate from calls/chat: load manuals/tickets/data, manage machines and people, and read session logs (what it said, what it filed) for audit.

## P3 - Latency + reach

- [x] **T9 Latency.** Trim the system prompt, run stock lookups in parallel, cap them to the top hits, keep replies short. Measure before/after.
- [x] **T10 Any industry.** Make wording and demo data industry-neutral so it fits any plant or machine shop; document how to swap in a different industry's data.

## Ideas worth doing (I suggest these; easy wins)

- [x] **T11 Quick-reply chips** in chat: "status", "stock", "service history", "list machines" - one tap, no typing.
- [ ] **T12 "Repeat that" / language toggle** mid-conversation.
- [ ] **T13 Per-machine QR stickers** so an operator scans the machine and the call opens already knowing which machine it is.
- [ ] **T14 Offline/"no fix found" still logs the question** so supervisors see gaps in the knowledge base.
- [ ] **T15 Session transcript export** (one call -> a shareable summary with sources and actions).

## Status

Starting at T1. This file is updated as tasks land.

## Round 3 (voice mode, palette, dashboard widgets, café demo) — done

- [x] Voice mode is a phone-call scene: reacting orb, bilingual state line, assistant words as
      subtitles (one sentence per turn), one Stop button. No chat bubbles/box in voice mode.
      Your own words are never shown. Read-back card and hazard overlay still appear on top.
- [x] Softer palette: deep-slate background, gentler blue accent, warmer greys; WCAG AA kept.
      Mirrored into the console. Emoji icons replaced with line SVGs.
- [x] Dashboard: call detail leads with widgets (machine + status, what happened, parts, who,
      how resolved, escalated, outcome); transcript collapsed behind "Show conversation".
      New **Help** tab explains every part in plain language.
- [x] Demo data swapped from CNC factory to a café / cloud kitchen (espresso, oven, mixer,
      fryer, chiller, dishwasher). Demo story: Espresso Machine 1 steam/water-leak → 12 March
      ticket + espresso manual (group head gasket) → reserve GHG-54 → notify. Chiller relay is
      out of stock. All tests and the eval updated; eval 18/20 on the offline embedder.

Still needs a real device/browser check: the Jarvis orb animation, mic capture/playback,
browser text-to-speech, and real Gemini voice. These cannot be verified in the sandbox.
