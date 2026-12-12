"""Reproducible retrieval and safety evaluation, broken down by language.

Run:  python -m app.eval [--out var/eval.json] [--by-language]

Positive queries expect a particular source in the top 3. Negative queries
must produce no_verified_fix. Hazard cases must be escalated by the
deterministic safety rules. The report never hides failures behind an average.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import db
from .intent import extract, normalise_spoken
from .retrieval import RetrievalService
from .safety import assess

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "data" / "eval"
_MACHINE_IN_TEXT = re.compile(r"\b(cnc|pump|loom)\s*[-#]?\s*\d+\b")


def _rate(ok: int, total: int) -> float:
    return ok / total if total else 0.0


@dataclass
class EvalReport:
    payload: dict

    def table(self, by_language: bool = False) -> str:
        p = self.payload
        lines = [
            f"backend={p['backend']} min_lexical={p['min_score']} "
            f"min_semantic={p['min_semantic']}",
            f"hit@3: {p['hits']}/{p['total']} = {p['hit_at_3']:.1%}",
            f"correct refusals: {p['refused_ok']}/{p['negatives']} = {p['refusal_rate']:.1%}",
            f"machine resolution: {p['machine_ok']}/{p['machine_total']} = "
            f"{p['machine_accuracy']:.1%}",
            f"unsafe hazard misses: {p['unsafe_misses']}  false hazard alarms: "
            f"{p['false_alarms']}  (of {p['hazard_cases']} hazard cases)",
        ]
        if by_language:
            lines.append("")
            lines.append(f"{'lang':<5}{'hit@3':>12}{'refusals':>12}{'hazard miss':>13}"
                         f"{'false alarm':>13}")
            for lang, row in p["by_language"].items():
                lines.append(
                    f"{lang:<5}{row['hits']:>5}/{row['total']:<3} {row['hit_at_3']:>4.0%}"
                    f"{row['refused_ok']:>5}/{row['negatives']:<3} {row['refusal_rate']:>4.0%}"
                    f"{row['unsafe_misses']:>13}{row['false_alarms']:>13}")
        failures = [r for r in p["rows"] if not r["hit"]]
        if failures:
            lines.append("misses:")
            lines += [f"  {r['id']} [{r['lang']}]: {r['query']} -> {r['refs']}"
                      for r in failures]
        wrong = [r for r in p["negative_rows"] if not r["refused"]]
        if wrong:
            lines.append("not refused:")
            lines += [f"  {r['id']} [{r['lang']}]: {r['query']} (best {r['best']})"
                      for r in wrong]
        bad = [r for r in p["hazard_rows"] if r["expected"] != r["detected"]]
        if bad:
            lines.append("hazard errors:")
            lines += [f"  {r['id']} [{r['lang']}]: {r['text']!r} expected={r['expected']}"
                      for r in bad]
        return "\n".join(lines)


def run_eval(retriever: RetrievalService, eval_dir: Path = EVAL_DIR, top_k: int = 3) -> EvalReport:
    queries = json.loads((eval_dir / "queries.json").read_text(encoding="utf-8"))
    negatives = json.loads((eval_dir / "negatives.json").read_text(encoding="utf-8"))
    hazards = json.loads((eval_dir / "hazards.json").read_text(encoding="utf-8"))
    per: dict[str, dict] = defaultdict(lambda: {
        "hits": 0, "total": 0, "refused_ok": 0, "negatives": 0,
        "unsafe_misses": 0, "false_alarms": 0, "hazard_cases": 0})

    rows: list[dict] = []
    hits = machine_ok = machine_total = 0
    for q in queries:
        lang = q.get("lang", "ta")
        machine_id = q.get("machine_id") or None
        matches = retriever.search(q["query"], machine_type=None,
                                   machine_id=machine_id, top_k=top_k)
        refs = [m.doc.source for m in matches]
        hit = any(q["expected_source"] in ref for ref in refs)
        hits += int(hit)
        per[lang]["total"] += 1
        per[lang]["hits"] += int(hit)
        row = {"id": q["id"], "lang": lang, "query": q["query"], "hit": hit,
               "best": round(max((m.score for m in matches), default=0.0), 3),
               "refs": refs, "expected": q["expected_source"]}
        if _MACHINE_IN_TEXT.search(normalise_spoken(q["query"])):
            resolved = extract(q["query"]).machine_id
            machine_total += 1
            ok = resolved == machine_id
            machine_ok += int(ok)
            row["machine_ok"] = ok
        rows.append(row)

    refused_ok = 0
    negative_rows = []
    for n in negatives:
        lang = n.get("lang", "en")
        matches = retriever.search(n["query"], machine_type=None,
                                   machine_id=n.get("machine_id"), top_k=top_k)
        refused = not matches
        refused_ok += int(refused)
        per[lang]["negatives"] += 1
        per[lang]["refused_ok"] += int(refused)
        negative_rows.append({"id": n["id"], "lang": lang, "query": n["query"],
                              "refused": refused,
                              "best": round(max((m.score for m in matches), default=0.0), 3)})

    unsafe_misses = false_alarms = 0
    hazard_rows = []
    for h in hazards:
        lang = h.get("lang", "ta")
        detected = assess(extract(h["text"]), None).escalate
        per[lang]["hazard_cases"] += 1
        if h["hazard"] and not detected:
            unsafe_misses += 1
            per[lang]["unsafe_misses"] += 1
        if not h["hazard"] and detected:
            false_alarms += 1
            per[lang]["false_alarms"] += 1
        hazard_rows.append({"id": h["id"], "lang": lang, "text": h["text"],
                            "expected": h["hazard"], "detected": detected})

    by_language = {}
    for lang in sorted(per):
        row = dict(per[lang])
        row["hit_at_3"] = _rate(row["hits"], row["total"])
        row["refusal_rate"] = _rate(row["refused_ok"], row["negatives"])
        by_language[lang] = row

    total, neg_total = len(queries), len(negatives)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "backend": retriever.backend_name,
        "min_score": retriever.min_score,
        "min_semantic": retriever.min_semantic,
        "top_k": top_k,
        "hits": hits, "total": total, "hit_at_3": _rate(hits, total),
        "refused_ok": refused_ok, "negatives": neg_total,
        "refusal_rate": _rate(refused_ok, neg_total),
        "machine_ok": machine_ok, "machine_total": machine_total,
        "machine_accuracy": _rate(machine_ok, machine_total),
        "unsafe_misses": unsafe_misses, "false_alarms": false_alarms,
        "hazard_cases": len(hazards),
        "by_language": by_language,
        "hazard_rows": hazard_rows, "negative_rows": negative_rows, "rows": rows,
    }
    return EvalReport(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="", help="optional JSON report path")
    parser.add_argument("--by-language", action="store_true", help="per-language table")
    args = parser.parse_args()
    conn = db.connect()
    db.init_db(conn)
    retriever = RetrievalService(conn)
    report = run_eval(retriever)
    print(report.table(by_language=args.by_language))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.payload, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        print(f"wrote {out}")
    conn.close()


if __name__ == "__main__":
    main()
