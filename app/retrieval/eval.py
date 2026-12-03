"""Retrieval evaluation: hit rate on 20 Tanglish queries + refusal rate on off-topic ones."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.retrieval.service import RetrievalService

EVAL_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "eval"


@dataclass
class EvalReport:
    total: int
    hits: int
    refused_ok: int
    negatives: int
    rows: list[dict]
    embedder: str
    min_score: float

    @property
    def hit_rate(self) -> float:
        return self.hits / self.total if self.total else 0.0

    @property
    def refusal_rate(self) -> float:
        return self.refused_ok / self.negatives if self.negatives else 0.0

    def to_dict(self) -> dict:
        return {"embedder": self.embedder, "min_score": self.min_score,
                "hit_rate": round(self.hit_rate, 3), "hits": self.hits, "total": self.total,
                "refusal_rate": round(self.refusal_rate, 3), "refused_ok": self.refused_ok,
                "negatives": self.negatives, "rows": self.rows}

    def table(self) -> str:
        lines = [f"embedder={self.embedder} min_score={self.min_score}",
                 f"{'id':<5}{'hit':<6}{'best':<8}query"]
        for r in self.rows:
            lines.append(f"{r['id']:<5}{'yes' if r['hit'] else 'NO':<6}{r['best']:<8}{r['query']}")
        lines.append(f"hit rate: {self.hits}/{self.total} = {self.hit_rate:.0%}")
        lines.append(f"correct refusals: {self.refused_ok}/{self.negatives} = {self.refusal_rate:.0%}")
        return "\n".join(lines)


def run_eval(service: RetrievalService, eval_dir: Path = EVAL_DIR, top_k: int = 5) -> EvalReport:
    queries = json.loads((eval_dir / "queries.json").read_text(encoding="utf-8"))
    negatives = json.loads((eval_dir / "negatives.json").read_text(encoding="utf-8"))
    truth: dict[str, list[str]] = json.loads((eval_dir / "ground_truth.json").read_text("utf-8"))
    rows, hits = [], 0
    for q in queries:
        res = service.retrieve(q["query"], q.get("machine_id", ""), top_k=top_k)
        refs = [h.source_ref for h in res.hits]
        hit = any(q["fault_id"] in truth.get(ref, []) for ref in refs)
        hits += hit
        rows.append({"id": q["id"], "query": q["query"], "fault_id": q["fault_id"], "hit": hit,
                     "best": round(res.best_score, 3), "refs": refs})
    refused = 0
    for n in negatives:
        refused += service.retrieve(n["query"], "", top_k=top_k).status == "no_verified_fix"
    return EvalReport(len(queries), hits, refused, len(negatives), rows,
                      service._embedder.name, service.min_score)
