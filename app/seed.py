"""Load seed machines, technicians and inventory (idempotent, never overwrites live stock)."""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.models import InventoryItem, Machine, Technician
from app.domain.store import Store

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"


def seed_all(store: Store, seed_dir: Path = SEED_DIR) -> dict[str, int]:
    counts = {"machines": 0, "technicians": 0, "inventory": 0}
    spec = {"machines": Machine, "technicians": Technician, "inventory": InventoryItem}
    for coll, model in spec.items():
        path = seed_dir / f"{coll}.json"
        if not path.exists():
            continue
        for row in json.loads(path.read_text(encoding="utf-8")):
            doc = model(**row).to_doc()
            if store.create(coll, doc["id"], doc):  # create-only: keeps edits and live stock
                counts[coll] += 1
    return counts
