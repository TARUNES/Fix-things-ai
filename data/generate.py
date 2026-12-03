"""Generate the SYNTHETIC demo corpus: manuals (PDF), tickets (CSV), repair chats (txt),
seed data (machines, technicians, inventory) and the retrieval eval set.

Deterministic (fixed seed), so results are reproducible. All content is fictional and must
not be used for real maintenance. Replace /data/corpus with your plant's real documents.

    python data/generate.py
"""

from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
SEED, CORPUS, EVAL = ROOT / "seed", ROOT / "corpus", ROOT / "eval"
TODAY = date(2026, 11, 30)  # corpus ends just before the demo date
rng = random.Random(42)

# ---------------------------------------------------------------- machines / people / stock
TAMIL_NUM = {1: "onnu", 3: "moonu", 5: "anju", 8: "ettu", 2: "rendu"}
MACHINES = [
    ("cnc-1", "CNC 1", "cnc", "seeyen"), ("cnc-3", "CNC 3", "cnc", "seeyen"),
    ("cnc-5", "CNC 5", "cnc", "seeyen"), ("cnc-8", "CNC 8", "cnc", "seeyen"),
    ("hyd-1", "Hydraulic Press 1", "hydraulic", "hydraulic press"),
    ("hyd-2", "Hydraulic Press 2", "hydraulic", "hydraulic press"),
    ("loom-1", "Loom 1", "loom", "loom"), ("loom-2", "Loom 2", "loom", "loom"),
    ("loom-5", "Loom 5", "loom", "loom"),
]
TECHS = [
    ("murugan", "Murugan", ["cnc", "hydraulic"]), ("selvi", "Selvi", ["cnc"]),
    ("karthik", "Karthik", ["hydraulic"]), ("anbu", "Anbu", ["loom"]),
    ("lakshmi", "Lakshmi", ["loom", "hydraulic"]),
]

# fault: id -> data. parts: (part_id, name). dt = typical downtime minutes.
FAULTS = {
    "spindle_bearing": dict(
        type="cnc", sym=["Spindle vibration and rising noise above 8000 rpm",
                         "Excessive spindle vibration, whining sound at high speed"],
        cause="Worn spindle bearing set; preload lost", fix="Replaced spindle bearing set and reset preload; ran 30 min warm-up cycle, vibration within limits",
        part=("BRG-7010", "Spindle bearing 7010"), dt=240,
        q=["spindle la vibration aagudhu, high speed la sathham varudhu",
           "spindle romba alluthu, bearing problem pola irukku"],
        chat=["{m} la spindle la vibration romba irukku, sathham um varudhu",
              "Bearing pochu pola irukku. High rpm la vibrate aagudha?",
              "Aamaam, 8000 rpm ku mela romba vibrate aagudhu",
              "Spindle bearing 7010 maathanum. Stock check pannu, naan vaaren",
              "Bearing maathitten, preload set pannitten. Ippo vibration illa"]),
    "coolant_pump_seal": dict(
        type="cnc", sym=["Coolant leaking from coolant pump housing onto the floor",
                         "Coolant leak at pump shaft, level dropping every shift"],
        cause="Worn mechanical seal on the coolant pump shaft", fix="Replaced coolant pump mechanical seal (manual page 41), cleaned tank, checked for leaks at full pressure",
        part=("SEAL-CP22", "Coolant pump seal 22mm"), dt=90,
        q=["coolant pump kitta leak aagudhu, thanni kasiyudhu",
           "coolant leak aagudhu, pump seal pochu pola"],
        chat=["{m} la coolant pump kitta leak aagudhu, kila thanni nikkudhu",
              "Pump seal pochu pola irukku. Shaft kitta paaru, ozhugudha?",
              "Aamaam shaft kitta irundhu thaan ozhugudhu",
              "Seal 22mm maathanum, manual page 41 la procedure irukku",
              "Seal maathitten. Leak illa, coolant level normal"]),
    "chip_conveyor": dict(
        type="cnc", sym=["Chip conveyor stops and motor trips on overload",
                         "Chip conveyor jammed with long swarf, belt not moving"],
        cause="Long chips wrapped around the conveyor; shear pin broken", fix="Cleared swarf, replaced shear pin and re-tensioned the conveyor chain",
        part=("PIN-SH6", "Conveyor shear pin 6mm"), dt=45,
        q=["chip conveyor nikkudhu, chips stuck aagudhu",
           "conveyor jam aagi motor trip aagudhu"],
        chat=["{m} chip conveyor nikkudhu, motor trip aagudhu",
              "Chips suthikittu irukkum. Shear pin paaru",
              "Shear pin odanjirukku",
              "Pudhu pin podu, chain tension um paaru",
              "Pin maathitten, conveyor odudhu"]),
    "atc_alignment": dict(
        type="cnc", sym=["Tool changer drops tool during change",
                         "ATC arm misaligned, tool not seating in spindle"],
        cause="ATC arm position drifted; gripper spring weak", fix="Re-taught ATC arm position and replaced gripper spring",
        part=("SPR-ATC", "ATC gripper spring"), dt=120,
        q=["tool changer tool ah drop pannudhu",
           "ATC la tool sariya sit aagala, alignment problem"],
        chat=["{m} la tool change appo tool keezhe vizhudhu",
              "ATC arm alignment poirukkum. Gripper spring um paaru",
              "Spring konjam loose ah irukku",
              "Spring maathi arm position re-teach pannu",
              "Done, ippo tool nalla sit aagudhu"]),
    "servo_overheat": dict(
        type="cnc", sym=["X-axis servo motor overheating, alarm 414",
                         "Servo overheat alarm on X axis after 2 hours running"],
        cause="Blocked cooling fan filter and failing fan", fix="Cleaned fan filter, replaced servo cooling fan; temperature stable at 55C",
        part=("FAN-SV80", "Servo cooling fan 80mm"), dt=60,
        q=["X axis servo motor romba soodu aagudhu, alarm varudhu",
           "servo overheat alarm 414 varudhu"],
        chat=["{m} X axis servo romba soodu, alarm 414 varudhu",
              "Fan filter dust adachirukkum. Fan sutthudha paaru",
              "Fan slow ah sutthudhu",
              "Fan maathidu, filter um clean pannu",
              "Maathitten, temperature normal ah irukku"]),
    "lube_low": dict(
        type="cnc", sym=["Lubrication low-level alarm and grinding noise from slideways",
                         "Axis slideway noisy, central lube not delivering"],
        cause="Cracked lube line fitting leaking oil; reservoir ran low", fix="Replaced lube line fitting, refilled reservoir, bled the lines",
        part=("LUBE-FIT4", "Lube line fitting 4mm"), dt=50,
        q=["lubrication low level alarm varudhu, axis la sathham",
           "lube oil kammi, slide way la grinding sathham"],
        chat=["{m} lube low alarm varudhu, axis la grinding sathham",
              "Lube line la leak irukkum. Fitting paaru",
              "Fitting la crack irukku, oil ozhugudhu",
              "Fitting maathi reservoir fill pannu, line bleed pannu",
              "Done, lube pressure normal"]),
    "chuck_pressure": dict(
        type="cnc", sym=["Hydraulic chuck clamp pressure dropping during cut",
                         "Workpiece loosens in chuck, clamp pressure low alarm"],
        cause="Accumulator pre-charge lost", fix="Re-charged accumulator with nitrogen to spec and tested clamp hold for 1 hour",
        part=("ACC-CH2", "Chuck accumulator 2L"), dt=100,
        q=["chuck clamp pressure kammi aagudhu",
           "hydraulic chuck la pressure drop, job loose aagudhu"],
        chat=["{m} chuck pressure kammi aagudhu, job loose aagudhu",
              "Accumulator charge poirukkum",
              "Pressure gauge 20 bar dhaan kaattudhu",
              "Nitrogen charge pannu, leak check pannu",
              "Charge pannitten, pressure hold aagudhu"]),
    "pump_cavitation": dict(
        type="hydraulic", sym=["Hydraulic pump whining noise and foamy oil in tank",
                               "Pump cavitation noise, oil foaming at reservoir"],
        cause="Clogged suction strainer and low oil level", fix="Replaced suction strainer, topped up oil to the mark and bled air from the line",
        part=("FLT-SUC10", "Suction strainer 10 micron"), dt=75,
        q=["hydraulic pump la whining sathham, oil la nurai varudhu",
           "pump romba sathham, oil foam aagudhu"],
        chat=["{m} pump la whining sathham, oil la nurai varudhu",
              "Suction strainer adachirukkum. Oil level um paaru",
              "Oil level kammi dhaan",
              "Strainer maathi oil top up pannu, air bleed pannu",
              "Done, sathham illa"]),
    "hose_hot_oil": dict(
        type="hydraulic", sym=["Hot oil spraying from high-pressure hose",
                               "Hydraulic hose burst, hot oil leak near the ram"],
        cause="Hose fatigue at the crimp; abrasion from rubbing on frame", fix="Machine isolated and depressurised by authorised technician; hose replaced and routed with clamp",
        part=("HOS-12", "Hydraulic hose 12mm 3000psi"), dt=180,
        q=["hydraulic hose la hot oil leak aagudhu",
           "press hose fail aagi oil spray aagudhu"],
        chat=["{m} hose la hot oil leak, spray aagudhu!",
              "Udane machine stop pannu, pakkam pogaadha. Supervisor ku sollu",
              "Stop pannitten, pressure release pannitten",
              "Hose maathanum, authorised technician mattum maathanum",
              "Hose maathitten, clamp pottu route sari pannitten"]),
    "pressure_low": dict(
        type="hydraulic", sym=["System pressure not reaching set value",
                               "Hydraulic pressure stuck at 60% of set point"],
        cause="Worn relief valve spring venting early", fix="Replaced relief valve cartridge and set pressure to 180 bar",
        part=("VLV-RLF", "Relief valve cartridge"), dt=110,
        q=["press la pressure set value ku varala",
           "system pressure kammi, relief valve problem pola"],
        chat=["{m} pressure set value ku varala, 110 bar dhaan",
              "Relief valve spring weak ah irukkum",
              "Valve la hissing sathham varudhu",
              "Relief valve cartridge maathi 180 bar set pannu",
              "Maathitten, pressure 180 varudhu"]),
    "cylinder_drift": dict(
        type="hydraulic", sym=["Ram cylinder drifts downward when held",
                               "Press cylinder cannot hold position, slow drift"],
        cause="Worn piston seal bypassing oil", fix="Replaced piston seal kit and honed the bore lightly",
        part=("SEAL-PST50", "Piston seal kit 50mm"), dt=200,
        q=["cylinder thaanaa keezhe irangudhu",
           "press cylinder drift aagudhu, hold aagala"],
        chat=["{m} cylinder thaanaa keezhe irangudhu",
              "Piston seal bypass aagudhu pola",
              "Hold pannina 5 mm drift aagudhu",
              "Seal kit maathanum, bore um paaru",
              "Seal kit maathitten, drift illa"]),
    "warp_break": dict(
        type="loom", sym=["Frequent warp thread breaks in the same zone",
                          "Warp breaks increased, reed wires damaged"],
        cause="Damaged reed wires and worn heddles cutting the yarn", fix="Replaced reed section and worn heddles; warp breaks back to normal",
        part=("REED-120", "Reed section 120 dent"), dt=70,
        q=["loom la warp thread adikadi aruthu pogudhu",
           "warp break romba, reed la problem irukku pola"],
        chat=["{m} la warp thread adikadi aruthu pogudhu",
              "Reed la damage irukkum. Oru zone la mattum dhaana?",
              "Aamaam, left side la mattum",
              "Reed section maathu, heddle um paaru",
              "Maathitten, break kammi aachu"]),
    "weft_sensor": dict(
        type="loom", sym=["Weft sensor causing false stops",
                          "Loom stops with weft break alarm but no break found"],
        cause="Dust on weft sensor lens and loose connector", fix="Cleaned sensor lens, re-seated connector, recalibrated sensitivity",
        part=("SNS-WEFT", "Weft sensor"), dt=30,
        q=["weft sensor false stop pannudhu",
           "loom thaanaa nikkudhu, weft sensor sariya illa"],
        chat=["{m} thaanaa nikkudhu, weft break nu kaattudhu aana break illa",
              "Sensor la dust irukkum. Connector um paaru",
              "Connector konjam loose",
              "Lens clean pannu, connector tight pannu, calibrate pannu",
              "Done, false stop illa"]),
    "rapier_belt": dict(
        type="loom", sym=["Rapier drive belt slipping, missed picks",
                          "Weft picks missing, rapier belt loose and glazed"],
        cause="Worn drive belt losing tension", fix="Replaced rapier drive belt and set tension to specification",
        part=("BLT-RAP", "Rapier drive belt"), dt=65,
        q=["rapier belt slip aagudhu, pick miss aagudhu",
           "loom la weft pick miss, belt loose pola"],
        chat=["{m} la rapier belt slip aagudhu, pick miss aagudhu",
              "Belt glaze aagiirukkum, tension paaru",
              "Tension kammi, belt shiny ah irukku",
              "Pudhu belt podu, tension set pannu",
              "Belt maathitten, pick miss illa"]),
    "brake_slip": dict(
        type="loom", sym=["Loom brake slipping, machine overruns after stop",
                          "Brake pad worn, loom keeps turning after stop signal"],
        cause="Worn brake pads and oil contamination", fix="Replaced brake pads and degreased the brake disc",
        part=("BRK-PAD", "Loom brake pad set"), dt=55,
        q=["loom brake slip aagudhu, overrun aagudhu",
           "machine nikkaama konjam odudhu, brake pad pochu"],
        chat=["{m} brake slip aagudhu, stop pannaalum konjam odudhu",
              "Brake pad pochu pola. Oil patta?",
              "Konjam oil irukku disc la",
              "Pad maathi disc degrease pannu",
              "Done, brake nalla pidikkudhu"]),
}

# stock: part -> qty (VLV-RLF = 0 on purpose, to exercise the out-of-stock path)
STOCK_OVERRIDE = {"BRG-7010": 3, "SEAL-CP22": 4, "VLV-RLF": 0, "HOS-12": 2}
FAULT_ORDER = list(FAULTS)


def machines_of(ftype: str) -> list[tuple]:
    return [m for m in MACHINES if m[2] == ftype]


def write_seed() -> None:
    SEED.mkdir(parents=True, exist_ok=True)
    machines = []
    for mid, name, mtype, spoken in MACHINES:
        num = int(name.split()[-1])
        word = TAMIL_NUM.get(num, str(num))
        aliases = {name, name.replace(" ", "-"), name.replace(" ", "").lower(),
                   f"{spoken} {word}", f"{spoken} {num}"}
        if mtype == "cnc":
            aliases |= {f"see en see {word}", f"cnc {word}"}
        machines.append(dict(id=mid, name=name, plant="Demo Plant", type=mtype,
                             aliases=sorted(aliases - {name}), active=True))
    technicians = [dict(id=tid, name=name, whatsapp_number=f"+91000000000{i + 1}",
                        telegram_chat_id="", skills=skills, on_shift=True)
                   for i, (tid, name, skills) in enumerate(TECHS)]
    seen: dict[str, tuple] = {}
    for f in FAULTS.values():
        seen[f["part"][0]] = (f["part"][1], f["type"])
    inventory = [dict(id=pid.lower(), name=n, qty=STOCK_OVERRIDE.get(pid, rng.randint(2, 8)),
                      reserved=0, machine_compat=[t]) for pid, (n, t) in sorted(seen.items())]
    (SEED / "machines.json").write_text(json.dumps(machines, indent=2), encoding="utf-8")
    (SEED / "technicians.json").write_text(json.dumps(technicians, indent=2), encoding="utf-8")
    (SEED / "inventory.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- tickets
def write_tickets(truth: dict) -> None:
    CORPUS.joinpath("tickets").mkdir(parents=True, exist_ok=True)
    rows = []
    # the demo story: CNC-3, 12 March 2026
    rows.append(dict(
        ticket_id="TKT-0312", date="2026-03-12", machine="CNC 3",
        symptom="Spindle vibration at high rpm and coolant leaking near the spindle housing",
        root_cause="Coolant leak from worn pump seal contaminated the spindle bearing; bearing worn",
        fix="Replaced spindle bearing 7010 and coolant pump seal (see manual page 41). Preload reset, 30 min warm-up OK",
        parts_used="BRG-7010 x1, SEAL-CP22 x1", notes="Downtime 4h. Check coolant seal whenever spindle vibration appears."))
    truth["TKT-0312"] = ["spindle_bearing", "coolant_pump_seal"]
    for i in range(59):
        fid = FAULT_ORDER[i % len(FAULT_ORDER)]
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))
        when = TODAY - timedelta(days=rng.randint(10, 520))
        tid = f"TKT-{1001 + i}"
        rows.append(dict(
            ticket_id=tid, date=when.isoformat(), machine=machine[1],
            symptom=rng.choice(f["sym"]), root_cause=f["cause"], fix=f["fix"],
            parts_used=f"{f['part'][0]} x1",
            notes=f"Downtime {f['dt'] + rng.randint(-15, 40)} min. Technician: {rng.choice(TECHS)[1]}."))
        truth[tid] = [fid]
    path = CORPUS / "tickets" / "tickets.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- chats
def write_chats(truth: dict) -> None:
    (CORPUS / "chats").mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    entries = []
    for i in range(40):
        fid = FAULT_ORDER[i % len(FAULT_ORDER)]
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))
        when = TODAY - timedelta(days=rng.randint(5, 480))
        if i == 0:  # the demo story thread
            fid, f, machine, when = "coolant_pump_seal", FAULTS["coolant_pump_seal"], MACHINES[1], date(2026, 3, 11)
        entries.append((when, fid, f, machine))
    entries.sort(key=lambda e: e[0])
    operators = ["Ravi", "Suresh", "Kumar", "Priya"]
    for when, fid, f, machine in entries:
        op, tech = rng.choice(operators), rng.choice(TECHS)[1]
        h = rng.randint(6, 20)
        d = f"{when.day:02d}/{when.month:02d}/{when.year % 100:02d}"
        for j, text in enumerate(f["chat"]):
            who = op if j in (0, 2) else tech
            lines.append(f"{d}, {h:02d}:{(j * 7 + 3) % 60:02d} - {who}: {text.format(m=machine[1])}")
        truth[f"Plant Repairs Chat {when.isoformat()}"] = truth.get(
            f"Plant Repairs Chat {when.isoformat()}", []) + [fid]
    (CORPUS / "chats" / "Plant_Repairs_Chat.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- manuals
CNC_SUBSYSTEMS = [
    ("Spindle assembly", "spindle_bearing", "Spindle bearing 7010 (BRG-7010)"),
    ("Spindle drive motor and belt", None, "Drive belt B-1180"),
    ("X-axis servo drive", "servo_overheat", "Servo cooling fan 80mm (FAN-SV80)"),
    ("Y-axis servo drive", None, "Ball screw nut kit"),
    ("Z-axis servo drive", None, "Brake coil assembly"),
    ("Automatic tool changer (ATC)", "atc_alignment", "ATC gripper spring (SPR-ATC)"),
    ("Chip conveyor", "chip_conveyor", "Conveyor shear pin 6mm (PIN-SH6)"),
    ("Central lubrication system", "lube_low", "Lube line fitting 4mm (LUBE-FIT4)"),
    ("Hydraulic chuck and clamp", "chuck_pressure", "Chuck accumulator 2L (ACC-CH2)"),
    ("Electrical cabinet and cooling", None, "Cabinet filter mat"),
    ("Door interlock and safety circuit", None, "Interlock switch assembly"),
    ("Coolant pump and filtration", "coolant_pump_seal", "Coolant pump seal 22mm (SEAL-CP22)"),
]


def _page_text(sub: str, kind: str, fault: dict | None, part: str, mtype: str) -> list[str]:
    s = sub.lower()
    if kind == "inspect":
        return [f"{sub}: inspection and daily checks",
                f"Perform these checks at the start of every shift on the {s}.",
                f"1. Look for oil, coolant or grease on and around the {s}; any new leak must be traced before running.",
                f"2. Listen for unusual noise during a short idle run; note any change from the last shift.",
                f"3. Check fasteners and guards on the {s} are tight and undamaged.",
                f"4. Record temperature and vibration readings in the shift log. Compare with the previous week.",
                f"Spare part on hand for this assembly: {part}.",
                "Stop the machine and call the supervisor if you see smoke, sparks, hot oil or smell burning."]
    if kind == "trouble":
        if fault:
            sym = fault["sym"][0]
            return [f"{sub}: troubleshooting",
                    f"Symptom: {sym}.",
                    f"Likely cause: {fault['cause']}.",
                    f"Recommended action: {fault['fix']}.",
                    f"Required spare: {fault['part'][1]} ({fault['part'][0]}).",
                    f"Typical downtime: about {fault['dt']} minutes.",
                    "If the symptom returns within one week, escalate to the supervisor for a full inspection.",
                    "Replacement procedure is on the next page."]
        return [f"{sub}: troubleshooting",
                f"Symptom: abnormal noise or heat from the {s}. Likely cause: wear or loose mounting.",
                f"Symptom: alarm shown for the {s}. Likely cause: sensor or wiring fault; check connectors first.",
                f"Symptom: reduced performance. Likely cause: contamination or low lubrication.",
                "Do not bypass safety circuits to clear an alarm.",
                f"Replacement part: {part}. Replacement procedure is on the next page."]
    # replace
    steps = [f"{sub}: replacement procedure",
             "Warning: switch off the main isolator, lock out and tag out before starting. This is a synthetic demonstration manual.",
             f"Part required: {part}.",
             f"1. Isolate power and release stored pressure from the {s}.",
             "2. Remove the guard and drain any fluid into a catch tray.",
             f"3. Remove the worn component from the {s}; keep fasteners in order.",
             "4. Fit the new component, torque fasteners to 24 Nm in a cross pattern.",
             "5. Refit the guard, restore power and run a 10 minute test at low load.",
             "6. Record the replacement in the work order and update stock."]
    if fault and fault["part"][0] == "SEAL-CP22":
        steps = [f"{sub}: coolant pump mechanical seal replacement",
                 "Warning: lock out and tag out the machine. Coolant may be hot. This is a synthetic demonstration manual.",
                 "Part required: Coolant pump seal 22mm (SEAL-CP22).",
                 "Symptoms that lead here: coolant leaking from the pump housing or shaft; coolant level dropping; coolant reaching the spindle housing and bearings.",
                 "1. Isolate power and close the coolant tank outlet valve.",
                 "2. Drain the pump housing and remove the pump motor coupling guard.",
                 "3. Remove the impeller nut and impeller, then slide out the old mechanical seal.",
                 "4. Clean the shaft and seat; fit the new seal with a light film of clean coolant, never grease.",
                 "5. Refit impeller, tighten the impeller nut to 18 Nm, restore the coupling guard.",
                 "6. Refill the tank, run the pump for 10 minutes and check for leaks at full pressure.",
                 "If coolant has reached the spindle, inspect the spindle bearings (see the spindle assembly section)."]
    return steps


def _simple_manual(title: str, mtype: str, subsystems: list[tuple]) -> list[list[str]]:
    pages = [[title, "Maintenance Manual (SYNTHETIC DEMO DOCUMENT)",
              "Fictional content created to demonstrate FixThings. Not for real maintenance."],
             ["Safety", "Stop the machine immediately and inform the supervisor on sparks, smoke, hot oil or a burning smell.",
              "Always lock out and tag out before maintenance. Never bypass interlocks."],
             ["Specifications and lubrication chart",
              "Lubricate moving parts every 40 operating hours with the grade stated on the machine plate.",
              "Record readings in the shift log."]]
    for sub, fid, part in subsystems:
        fault = FAULTS.get(fid) if fid else None
        for kind in ("inspect", "trouble", "replace"):
            pages.append(_page_text(sub, kind, fault, part, mtype))
    return pages


def build_manuals(truth: dict) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    out = CORPUS / "manuals"
    out.mkdir(parents=True, exist_ok=True)
    hyd = [("Hydraulic pump", "pump_cavitation", "Suction strainer 10 micron (FLT-SUC10)"),
           ("Pressure relief valve", "pressure_low", "Relief valve cartridge (VLV-RLF)"),
           ("Ram cylinder", "cylinder_drift", "Piston seal kit 50mm (SEAL-PST50)"),
           ("Hoses and fittings", "hose_hot_oil", "Hydraulic hose 12mm 3000psi (HOS-12)"),
           ("Reservoir and filtration", None, "Return filter element")]
    loom = [("Warp stop and reed", "warp_break", "Reed section 120 dent (REED-120)"),
            ("Weft insertion sensor", "weft_sensor", "Weft sensor (SNS-WEFT)"),
            ("Rapier drive", "rapier_belt", "Rapier drive belt (BLT-RAP)"),
            ("Brake and clutch", "brake_slip", "Loom brake pad set (BRK-PAD)"),
            ("Let-off and take-up", None, "Take-up roller cover")]

    def render(fname: str, title: str, pages: list[list[str]]) -> None:
        c = canvas.Canvas(str(out / fname), pagesize=A4)
        for n, lines in enumerate(pages, start=1):
            y = 800
            c.setFont("Helvetica-Bold", 13)
            c.drawString(50, y, lines[0][:90])
            c.setFont("Helvetica", 10)
            for line in lines[1:]:
                y -= 20
                # naive wrap
                words, cur = line.split(), ""
                for w in words:
                    if len(cur) + len(w) > 95:
                        c.drawString(50, y, cur)
                        y -= 14
                        cur = w
                    else:
                        cur = f"{cur} {w}".strip()
                c.drawString(50, y, cur)
            c.setFont("Helvetica", 8)
            c.drawString(50, 30, f"{title} - page {n}")
            c.showPage()
        c.save()

    # CNC: 3 front pages + 12*3 = 39; add 2 intro pages so the coolant pump seal lands on page 41
    cnc_pages = _simple_manual("CNC Manual", "cnc", CNC_SUBSYSTEMS)
    cnc_pages.insert(2, ["Daily operator checklist", "Check coolant level, lube level, air pressure and chip conveyor before the first part.",
                         "Report any alarm in the shift log."])
    cnc_pages.insert(3, ["Table of contents", "Sections: spindle, drives, tool changer, chip conveyor, lubrication, chuck, cabinet, safety, coolant pump."])
    assert len(cnc_pages) == 41 and cnc_pages[40][0].startswith("Coolant pump"), len(cnc_pages)
    render("CNC_Manual.pdf", "CNC Manual", cnc_pages)
    render("Hydraulic_Pump_Manual.pdf", "Hydraulic Pump Manual", _simple_manual("Hydraulic Pump Manual", "hydraulic", hyd))
    render("Textile_Loom_Manual.pdf", "Textile Loom Manual", _simple_manual("Textile Loom Manual", "loom", loom))

    for title, pages, subs, offset in (("CNC Manual", cnc_pages, CNC_SUBSYSTEMS, 5),
                                       ("Hydraulic Pump Manual", None, hyd, 3),
                                       ("Textile Loom Manual", None, loom, 3)):
        for i, (_, fid, _) in enumerate(subs):
            if fid:
                base = offset + i * 3
                for k in (2, 3):  # troubleshooting + replacement pages (1-indexed)
                    truth[f"{title} p.{base + k}"] = [fid]
    truth["CNC Manual p.41"] = ["coolant_pump_seal"]


def write_eval(truth: dict) -> None:
    EVAL.mkdir(parents=True, exist_ok=True)
    queries = []
    for i, fid in enumerate(FAULT_ORDER):
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))[0]
        queries.append(dict(id=f"q{len(queries) + 1:02d}", query=f["q"][0],
                            machine_id=machine if i % 5 else "", fault_id=fid))
    for fid in ("spindle_bearing", "coolant_pump_seal", "pump_cavitation", "warp_break", "rapier_belt"):
        f = FAULTS[fid]
        queries.append(dict(id=f"q{len(queries) + 1:02d}", query=f["q"][1],
                            machine_id=rng.choice(machines_of(f["type"]))[0], fault_id=fid))
    negatives = [dict(id=f"n{i + 1}", query=q, machine_id="") for i, q in enumerate([
        "canteen la fan sathham varudhu", "printer la paper jam aagudhu",
        "office AC la thanni ozhugudhu", "forklift tyre puncture aagiduchu"])]
    (EVAL / "queries.json").write_text(json.dumps(queries, indent=2, ensure_ascii=False), encoding="utf-8")
    (EVAL / "negatives.json").write_text(json.dumps(negatives, indent=2, ensure_ascii=False), encoding="utf-8")
    (EVAL / "ground_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")


def main() -> None:
    truth: dict[str, list[str]] = {}
    write_seed()
    write_tickets(truth)
    write_chats(truth)
    build_manuals(truth)
    write_eval(truth)
    print(f"seed + corpus written under {ROOT}")


if __name__ == "__main__":
    main()
