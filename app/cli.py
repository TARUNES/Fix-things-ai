"""Command line: seed data, ingest documents, run the eval.

    python -m app.cli seed
    python -m app.cli ingest [--dir data/corpus]
    python -m app.cli eval [--min-hit-rate 0.7] [--out reports/eval.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config import get_settings
from app.domain.store import build_store
from app.ingest.pipeline import ingest_directory
from app.retrieval.eval import run_eval
from app.retrieval.models import build_embedder, build_text_model
from app.retrieval.service import RetrievalService
from app.seed import seed_all


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fixthings")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="load machines, technicians, inventory")
    ing = sub.add_parser("ingest", help="parse, chunk, embed and index a corpus folder")
    ing.add_argument("--dir", default="data/corpus")
    ev = sub.add_parser("eval", help="retrieval hit-rate on the Tanglish eval set")
    ev.add_argument("--min-hit-rate", type=float, default=0.0)
    ev.add_argument("--out", default="")
    args = parser.parse_args(argv)

    settings = get_settings()
    store = build_store(settings)

    if args.cmd == "seed":
        print(json.dumps(seed_all(store)))
        return 0
    embedder = build_embedder(settings)
    if args.cmd == "ingest":
        seed_all(store)
        for rec in ingest_directory(store, embedder, Path(args.dir)):
            flag = "ok " if rec.status == "indexed" else "ERR"
            print(f"{flag} {rec.source_type:<7} {rec.filename:<28} chunks={rec.chunks} {rec.error}")
        return 0
    service = RetrievalService(store, embedder, build_text_model(settings), settings)
    report = run_eval(service)
    print(report.table())
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
                                  encoding="utf-8")
    if report.hit_rate < args.min_hit_rate:
        print(f"FAIL: hit rate {report.hit_rate:.0%} below floor {args.min_hit_rate:.0%}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
