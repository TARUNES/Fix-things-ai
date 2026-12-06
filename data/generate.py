"""Generate the SYNTHETIC demo corpus for a 3D-PRINT FARM, so a modern hackathon audience
instantly gets the machines (FDM printers, a resin printer, a filament dryer) and the faults
(nozzle clogs, bed adhesion, layer shift, FEP film, LCD, wet filament).

Outputs (the schema the pipeline expects):
  data/seed/{machines,technicians,inventory}.json
  data/corpus/manuals/*.pdf, data/corpus/tickets/tickets.csv, data/corpus/chats/*.txt
  data/eval/{queries,negatives,ground_truth}.json

Deterministic (fixed seed). All content is fictional and not for real maintenance.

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
TODAY = date(2026, 11, 30)
rng = random.Random(42)

# machine id -> (name, type, spoken aliases)
MACHINES = [
    ("printer-a1", "Printer A1", "fdm", ["printer a1", "printer one", "a1 printer", "fdm 1"]),
    ("printer-a2", "Printer A2", "fdm", ["printer a2", "printer two", "a2 printer", "fdm 2"]),
    ("printer-a3", "Printer A3", "fdm", ["printer a3", "printer three", "a3 printer", "fdm 3"]),
    ("printer-a4", "Printer A4", "fdm", ["printer a4", "printer four", "a4 printer", "fdm 4"]),
    ("printer-a5", "Printer A5", "fdm", ["printer a5", "printer five", "a5 printer", "fdm 5"]),
    ("printer-a6", "Printer A6", "fdm", ["printer a6", "printer six", "a6 printer", "fdm 6"]),
    ("fdm-xl-1", "FDM XL 1", "fdm", ["fdm xl one", "xl printer one", "large format one"]),
    ("fdm-xl-2", "FDM XL 2", "fdm", ["fdm xl two", "xl printer two", "large format two"]),
    ("resin-1", "Resin Printer 1", "resin", ["resin printer", "resin one", "sla printer", "resin 1"]),
    ("resin-2", "Resin Printer 2", "resin", ["resin two", "resin printer two", "sla printer two", "resin 2"]),
    ("filament-dryer", "Filament Dryer", "dryer", ["dryer", "filament dryer"]),
    ("filament-dryer-2", "Filament Dryer 2", "dryer", ["dryer two", "filament dryer two", "dryer 2"]),
]
TECHS = [
    ("arjun", "Arjun", ["fdm"]),
    ("meera", "Meera", ["resin", "dryer"]),
    ("sanjay", "Sanjay", ["fdm", "resin"]),
    ("nithya", "Nithya", ["fdm", "dryer"]),
    ("vikram", "Vikram", ["fdm", "resin"]),
    ("zubin", "Zubin", ["fdm", "dryer"]),
    ("farah", "Farah", ["resin", "dryer"]),
]

# fault id -> data. part=(PART-ID, name). dt = typical downtime minutes.
FAULTS = {
    "nozzle_clog": dict(
        type="fdm",
        sym=["Under-extrusion and clicking, the 0.4mm nozzle is partly clogged",
             "No filament coming out, nozzle fully clogged"],
        cause="Clogged 0.4mm nozzle",
        fix="Replaced the 0.4mm nozzle and did a cold pull (FDM manual page 7)",
        part=("NOZ-04", "0.4mm brass nozzle"), dt=30,
        q=["printer a1 la nozzle block aagudhu, under extrusion, clicking sound",
           "nozzle clog aagudhu, filament varala"],
        chat=["{m} la under extrusion, clicking sound varudhu",
              "Nozzle block aagi irukkum. Cold pull pannu",
              "Aamaam, filament seekram varala",
              "0.4mm nozzle maathanum, manual page 7 la steps irukku",
              "Nozzle maathi cold pull pannitten. Ippo clean ah varudhu"]),
    "bed_adhesion": dict(
        type="fdm",
        sym=["First layer not sticking, prints detach from the bed",
             "Warping, the print lifts off the build plate"],
        cause="Poor first-layer adhesion and a worn build sheet",
        fix="Re-levelled the bed, set the Z-offset and replaced the PEI build sheet",
        part=("PEI-SHEET", "PEI build sheet"), dt=25,
        q=["first layer ottala, print detach aagudhu",
           "bed la print warp aagudhu, corner lift"],
        chat=["{m} la first layer ottala, print detach aagudhu",
              "Bed level check pannu, PEI sheet pochu pola",
              "Aamaam, corner lift aagudhu",
              "Bed level pannu, Z-offset set pannu, PEI sheet maathu",
              "Level pannitten, sheet maathitten. Ippo stick aagudhu"]),
    "layer_shift": dict(
        type="fdm",
        sym=["Layer shift mid-print, the print is misaligned",
             "Shifted layers, the drive belt is loose"],
        cause="Loose GT2 drive belt and a slipping pulley grub screw",
        fix="Tensioned the GT2 belt and tightened the pulley grub screw",
        part=("BELT-GT2", "GT2 drive belt"), dt=40,
        q=["layer shift aagudhu, print misalign aagudhu",
           "print shift aagudhu, belt loose pola"],
        chat=["{m} la layer shift aagudhu, print misalign",
              "Belt loose ah irukkum. Pulley grub screw paaru",
              "Aamaam, belt konjam loose",
              "GT2 belt tension pannu, grub screw tighten pannu",
              "Tension pannitten, shift illa"]),
    "extruder_jam": dict(
        type="fdm",
        sym=["Extruder clicking and the filament is grinding",
             "Jam in the bowden tube, extruder skipping"],
        cause="Worn PTFE bowden tube causing jams",
        fix="Replaced the PTFE bowden tube and cleared the jam",
        part=("PTFE-TUBE", "PTFE bowden tube"), dt=35,
        q=["extruder click pannudhu, filament grind aagudhu",
           "bowden tube la jam aagudhu, extruder skip"],
        chat=["{m} la extruder click pannudhu, filament grind aagudhu",
              "Bowden tube pochu pola, jam aagudhu",
              "Aamaam, filament skip aagudhu",
              "PTFE tube maathi jam clear pannu",
              "Tube maathitten, smooth ah feed aagudhu"]),
    "hotend_thermistor": dict(
        type="fdm",
        sym=["Hotend temperature spiking, thermal runaway alarm",
             "Heater error and a burning smell from the hotend"],
        cause="Failing thermistor and a loose heater cartridge",
        fix="Replaced the hotend thermistor and reseated the heater cartridge",
        part=("THRM-100", "Hotend thermistor"), dt=50,
        q=["hotend temperature spike aagudhu, thermal runaway alarm",
           "hotend la burning smell varudhu, heater error"],
        chat=["{m} la hotend temperature spike aagudhu, alarm varudhu",
              "Udane printer stop pannu, burning smell na risk. Supervisor ku sollu",
              "Stop pannitten",
              "Thermistor maathi heater reseat pannanum, authorised technician mattum",
              "Thermistor maathitten, temperature stable"]),
    "resin_fep": dict(
        type="resin",
        sym=["Prints sticking to the FEP, the resin tank is cloudy",
             "FEP film clouded, resin prints failing"],
        cause="Worn FEP film in the resin vat",
        fix="Replaced the FEP film and re-tensioned the vat",
        part=("FEP-FILM", "nFEP film"), dt=45,
        q=["resin tank la FEP cloudy aagudhu, print stick aagudhu",
           "resin print fail aagudhu, FEP film pochu"],
        chat=["{m} la print FEP la stick aagudhu, tank cloudy",
              "FEP film pochu pola. Tank la scratch irukka?",
              "Aamaam, cloudy ah irukku",
              "FEP film maathi vat re-tension pannu",
              "Film maathitten, print release aagudhu"]),
    "resin_lcd": dict(
        type="resin",
        sym=["Resin prints failing, the mono LCD has dead pixels",
             "Exposure uneven, the mono LCD is worn out"],
        cause="Worn 6K mono LCD panel",
        fix="Replaced the 6K mono LCD and recalibrated exposure",
        part=("LCD-6K", "6K mono LCD"), dt=60,
        q=["resin print fail aagudhu, LCD dead pixel irukku",
           "resin la exposure uneven, LCD maathanum"],
        chat=["{m} la resin print fail, LCD la dead pixel",
              "Mono LCD worn out aagi irukkum",
              "Aamaam, exposure uneven",
              "6K mono LCD maathi exposure calibrate pannu",
              "LCD maathitten, print sharp ah irukku"]),
    "dryer_heater": dict(
        type="dryer",
        sym=["Filament dryer not heating, the filament stays wet",
             "Dryer heater dead, humidity staying high"],
        cause="Failed dryer heating element",
        fix="Replaced the filament dryer heating element",
        part=("DRY-HEAT", "Dryer heating element"), dt=30,
        q=["filament dryer heat aagala, filament wet ah irukku",
           "dryer la heat varala, humidity high"],
        chat=["{m} heat aagala, filament wet ah irukku",
              "Heating element fail aagi irukkum",
              "Aamaam, dryer cold ah irukku",
              "Dryer heating element maathu",
              "Element maathitten, heat vanthudhu"]),
}

# LCD kept at 0 to exercise the out-of-stock path
STOCK_OVERRIDE = {"NOZ-04": 6, "LCD-6K": 0, "FEP-FILM": 3}

# Additional non-fault stock makes the setup/inventory screens feel like a working stores room.
EXTRA_PARTS = [
    dict(id="bed-24v", name="24V heated bed assembly", qty=2, reserved=0, machine_compat=["fdm"]),
    dict(id="extruder-kit", name="Dual-drive extruder gear kit", qty=5, reserved=0, machine_compat=["fdm"]),
    dict(id="nozzle-06", name="0.6mm hardened steel nozzle", qty=8, reserved=0, machine_compat=["fdm"]),
    dict(id="silicone-sock", name="Hotend silicone sock", qty=12, reserved=0, machine_compat=["fdm"]),
    dict(id="resin-vat", name="Replacement resin vat", qty=2, reserved=0, machine_compat=["resin"]),
    dict(id="dryer-filter", name="Dryer recirculation filter", qty=6, reserved=0, machine_compat=["dryer"]),
]
FAULT_ORDER = list(FAULTS)


def machines_of(ftype: str) -> list[tuple]:
    return [m for m in MACHINES if m[2] == ftype]


def write_seed() -> None:
    SEED.mkdir(parents=True, exist_ok=True)
    machines = []
    for mid, name, mtype, aliases in MACHINES:
        al = set(aliases) | {name, name.replace(" ", "-"), name.replace(" ", "").lower()}
        machines.append(dict(id=mid, name=name, plant="Print Farm", type=mtype,
                             aliases=sorted(a for a in al if a != name), active=True))
    technicians = [dict(id=tid, name=name, whatsapp_number=f"+91000000000{i + 1}",
                        telegram_chat_id="", skills=skills, on_shift=True)
                   for i, (tid, name, skills) in enumerate(TECHS)]
    parts: dict[str, tuple] = {}
    for f in FAULTS.values():
        parts[f["part"][0]] = (f["part"][1], f["type"])
    inventory = [dict(id=pid.lower(), name=n, qty=STOCK_OVERRIDE.get(pid, rng.randint(2, 8)),
                      reserved=0, machine_compat=[t]) for pid, (n, t) in sorted(parts.items())]
    inventory.extend(EXTRA_PARTS)
    (SEED / "machines.json").write_text(json.dumps(machines, indent=2), encoding="utf-8")
    (SEED / "technicians.json").write_text(json.dumps(technicians, indent=2), encoding="utf-8")
    (SEED / "inventory.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")


def write_tickets(truth: dict) -> None:
    (CORPUS / "tickets").mkdir(parents=True, exist_ok=True)
    rows = [dict(
        ticket_id="TKT-0312", date="2026-03-12", machine="Printer A1",
        symptom="Under-extrusion and clicking on Printer A1; the 0.4mm nozzle is clogged",
        root_cause="Clogged 0.4mm nozzle starving the hotend of filament",
        fix="Replaced the 0.4mm nozzle and did a cold pull (see FDM manual page 7)",
        parts_used="NOZ-04 x1", notes="Downtime 30 min. Check the nozzle whenever you see clicking or under-extrusion.")]
    truth["TKT-0312"] = ["nozzle_clog"]
    for i in range(71):
        fid = FAULT_ORDER[i % len(FAULT_ORDER)]
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))
        when = TODAY - timedelta(days=rng.randint(10, 420))
        tid = f"TKT-{1001 + i}"
        rows.append(dict(
            ticket_id=tid, date=when.isoformat(), machine=machine[1],
            symptom=rng.choice(f["sym"]), root_cause=f["cause"], fix=f["fix"],
            parts_used=f"{f['part'][0]} x1",
            notes=f"Downtime {f['dt'] + rng.randint(-10, 30)} min. Technician: {rng.choice(TECHS)[1]}."))
        truth[tid] = [fid]
    path = CORPUS / "tickets" / "tickets.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def write_chats(truth: dict) -> None:
    (CORPUS / "chats").mkdir(parents=True, exist_ok=True)
    entries = []
    for i in range(40):
        fid = FAULT_ORDER[i % len(FAULT_ORDER)]
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))
        when = TODAY - timedelta(days=rng.randint(5, 380))
        if i == 0:  # the demo story thread
            fid, f, machine, when = ("nozzle_clog", FAULTS["nozzle_clog"], MACHINES[0],
                                     date(2026, 3, 11))
        entries.append((when, fid, f, machine))
    entries.sort(key=lambda e: e[0])
    operators = ["Ravi", "Suresh", "Kumar", "Anita"]
    lines = []
    for when, fid, f, machine in entries:
        op, tech = rng.choice(operators), rng.choice(TECHS)[1]
        d = f"{when.day:02d}/{when.month:02d}/{when.year % 100:02d}"
        h = rng.randint(7, 20)
        for j, text in enumerate(f["chat"]):
            who = op if j in (0, 2) else tech
            lines.append(f"{d}, {h:02d}:{(j * 7 + 3) % 60:02d} - {who}: {text.format(m=machine[1])}")
        key = f"Print Farm Repairs Chat {when.isoformat()}"
        truth[key] = truth.get(key, []) + [fid]
    (CORPUS / "chats" / "Print_Farm_Repairs_Chat.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")


FDM_SUB = [
    ("Hotend and nozzle", "nozzle_clog", "0.4mm brass nozzle (NOZ-04)"),
    ("Build plate and bed", "bed_adhesion", "PEI build sheet (PEI-SHEET)"),
    ("Motion and belts", "layer_shift", "GT2 drive belt (BELT-GT2)"),
    ("Extruder and bowden", "extruder_jam", "PTFE bowden tube (PTFE-TUBE)"),
    ("Thermal and safety", "hotend_thermistor", "Hotend thermistor (THRM-100)"),
]
RESIN_SUB = [
    ("Resin vat and FEP", "resin_fep", "nFEP film (FEP-FILM)"),
    ("Mono LCD and exposure", "resin_lcd", "6K mono LCD (LCD-6K)"),
    ("Z axis and build plate", None, "Z-axis lead screw"),
    ("Wash and cure", None, "Cure UV array"),
]
DRYER_SUB = [
    ("Heater and fan", "dryer_heater", "Dryer heating element (DRY-HEAT)"),
    ("Humidity sensor", None, "Humidity sensor"),
]


def _page(sub: str, kind: str, fault: dict | None, part: str) -> list[str]:
    s = sub.lower()
    if kind == "inspect":
        return [f"{sub}: daily checks",
                f"Check the {s} at the start of each print shift.",
                f"1. Look for filament debris, resin or loose fasteners around the {s}.",
                "2. Run a short test print and watch the first few layers for problems.",
                f"3. Check that covers and guards on the {s} are fitted.",
                f"On-hand spare for this part: {part}.",
                "Stop the printer and call the supervisor on smoke, a burning smell or a thermal alarm."]
    if kind == "trouble":
        if fault:
            return [f"{sub}: troubleshooting",
                    f"Symptom: {fault['sym'][0]}.",
                    f"Likely cause: {fault['cause']}.",
                    f"Recommended action: {fault['fix']}.",
                    f"Required spare: {fault['part'][1]} ({fault['part'][0]}).",
                    f"Typical downtime: about {fault['dt']} minutes.",
                    "If it returns within a week, escalate to the supervisor. Replacement is on the next page."]
        return [f"{sub}: troubleshooting",
                f"Symptom: unusual noise, heat or poor prints from the {s}. Likely cause: wear or a loose part.",
                f"Symptom: an alarm for the {s}. Likely cause: a sensor or wiring fault; check connectors.",
                f"Replacement part: {part}. Replacement procedure is on the next page."]
    steps = [f"{sub}: replacement procedure",
             "Warning: switch off and unplug the printer, and let the hotend cool. Synthetic demo manual.",
             f"Part required: {part}.",
             f"1. Power off and let the {s} cool to a safe temperature.",
             "2. Remove the cover and note the wiring before disconnecting.",
             f"3. Remove the worn part from the {s}; keep fasteners in order.",
             "4. Fit the new part and tighten evenly; reconnect wiring.",
             "5. Restore power and run a short test print.",
             "6. Record the work in the ticket and update the spare-part stock."]
    if fault and fault["part"][0] == "NOZ-04":
        steps = ["Hotend and nozzle: nozzle replacement",
                 "Warning: the hotend is hot. Heat to 240C to loosen, then work carefully. Synthetic demo manual.",
                 "Part required: 0.4mm brass nozzle (NOZ-04).",
                 "Symptoms that lead here: under-extrusion, clicking, or no filament from a clogged nozzle.",
                 "1. Heat the hotend to 240C and retract the filament.",
                 "2. Hold the heater block and unscrew the old nozzle.",
                 "3. Fit the new 0.4mm nozzle and nip it tight at temperature.",
                 "4. Do a cold pull to clear any debris in the melt zone.",
                 "5. Reset the Z-offset and print a first-layer test.",
                 "6. Check flow and that clicking is gone."]
    return steps


def _manual(title: str, subs: list[tuple], front_extra: list[list[str]]) -> list[list[str]]:
    pages = [[title, "Maintenance Manual (SYNTHETIC DEMO DOCUMENT)",
              "Fictional content to demonstrate FixThings. Not for real maintenance."],
             ["Safety", "Stop the printer and tell the supervisor on smoke, a burning smell or a thermal alarm.",
              "Always switch off and unplug before any work; let the hotend cool."]]
    pages += front_extra
    for sub, fid, part in subs:
        fault = FAULTS.get(fid) if fid else None
        for kind in ("inspect", "trouble", "replace"):
            pages.append(_page(sub, kind, fault, part))
    return pages


def build_manuals(truth: dict) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    out = CORPUS / "manuals"
    out.mkdir(parents=True, exist_ok=True)

    def render(fname: str, title: str, pages: list[list[str]]) -> None:
        c = canvas.Canvas(str(out / fname), pagesize=A4)
        for n, lines in enumerate(pages, start=1):
            y = 800
            c.setFont("Helvetica-Bold", 13)
            c.drawString(50, y, lines[0][:90])
            c.setFont("Helvetica", 10)
            for line in lines[1:]:
                y -= 20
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

    # FDM manual: 4 front pages, then Hotend/nozzle inspect/trouble/replace on pages 5/6/7.
    fdm = _manual("FDM Printer", FDM_SUB, front_extra=[
        ["Daily checklist", "Check the nozzle, bed level, belts and filament path before the shift.",
         "Report any thermal alarm in the shift log."],
        ["Contents", "Sections: hotend and nozzle, build plate, motion and belts, extruder, thermal and safety."]])
    assert fdm[6][0] == "Hotend and nozzle: nozzle replacement", (len(fdm), fdm[6][0])
    # Filenames without "Manual" so the ingested source name is e.g. "FDM Printer".
    render("FDM_Printer.pdf", "FDM Printer", fdm)
    render("Resin_Printer.pdf", "Resin Printer", _manual("Resin Printer", RESIN_SUB, front_extra=[]))
    render("Filament_Dryer.pdf", "Filament Dryer", _manual("Filament Dryer", DRYER_SUB, front_extra=[]))

    for title, subs, offset in (("FDM Printer", FDM_SUB, 4),
                                ("Resin Printer", RESIN_SUB, 2),
                                ("Filament Dryer", DRYER_SUB, 2)):
        for i, (_, fid, _) in enumerate(subs):
            if fid:
                base = offset + i * 3
                for k in (2, 3):  # trouble + replace
                    truth[f"{title} p.{base + k}"] = [fid]
    truth["FDM Printer p.7"] = ["nozzle_clog"]


def write_eval(truth: dict) -> None:
    EVAL.mkdir(parents=True, exist_ok=True)
    queries = []
    for i, fid in enumerate(FAULT_ORDER):
        f = FAULTS[fid]
        machine = rng.choice(machines_of(f["type"]))[0]
        queries.append(dict(id=f"q{len(queries) + 1:02d}", query=f["q"][0],
                            machine_id=machine if i % 3 else "", fault_id=fid))
    extra = ["nozzle_clog", "bed_adhesion", "layer_shift", "extruder_jam", "hotend_thermistor",
             "resin_fep", "resin_lcd", "dryer_heater", "nozzle_clog", "resin_fep", "layer_shift",
             "bed_adhesion"]
    for fid in extra[: 20 - len(queries)]:
        f = FAULTS[fid]
        queries.append(dict(id=f"q{len(queries) + 1:02d}", query=f["q"][1],
                            machine_id=rng.choice(machines_of(f["type"]))[0], fault_id=fid))
    negatives = [dict(id=f"n{i + 1}", query=q, machine_id="") for i, q in enumerate([
        "canteen la fan sathham varudhu", "wifi router restart pannanum",
        "billing software hang aagudhu", "car la tyre puncture aagiduchu"])]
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
    print(f"3D print-farm demo corpus written under {ROOT}")


if __name__ == "__main__":
    main()
