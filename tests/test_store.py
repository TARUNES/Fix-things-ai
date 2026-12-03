import os
import threading

import pytest
from pydantic import ValidationError

from app.domain.models import InventoryItem, Machine, Technician, WorkOrder
from app.domain.store import MemoryStore


def stores(tmp_path):
    out = [MemoryStore(), MemoryStore(str(tmp_path / "s.json"))]
    if os.environ.get("FIRESTORE_EMULATOR_HOST"):  # contract test against the emulator
        from app.domain.store import FirestoreStore

        out.append(FirestoreStore("demo-fixthings"))
    return out


def test_crud_roundtrip(tmp_path):
    for s in stores(tmp_path):
        s.put("machines", "cnc-3", Machine(id="CNC 3", name="CNC 3", type="cnc").to_doc())
        got = s.get("machines", "cnc-3")
        assert got["name"] == "CNC 3" and got["id"] == "cnc-3"
        assert s.get("machines", "missing") is None
        s.delete("machines", "cnc-3")
        assert s.get("machines", "cnc-3") is None


def test_create_is_exclusive():
    s = MemoryStore()
    assert s.create("k", "a", {"v": 1}) is True
    assert s.create("k", "a", {"v": 2}) is False
    assert s.get("k", "a")["v"] == 1


def test_list_filters_and_order():
    s = MemoryStore()
    s.put("c", "1", {"id": "1", "t": "x", "tags": ["a", "b"], "n": 2})
    s.put("c", "2", {"id": "2", "t": "y", "tags": ["b"], "n": 1})
    assert len(s.list("c", where=[("tags", "array_contains", "a")])) == 1
    assert [d["id"] for d in s.list("c", order_by="n")] == ["2", "1"]
    assert [d["id"] for d in s.list("c", order_by="n", descending=True, limit=1)] == ["1"]


def test_update_is_atomic_under_threads():
    s = MemoryStore()
    s.put("n", "ctr", {"v": 0})

    def bump():
        for _ in range(200):
            s.update("n", "ctr", lambda d: {**d, "v": d["v"] + 1})

    threads = [threading.Thread(target=bump) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert s.get("n", "ctr")["v"] == 1000


def test_file_persistence(tmp_path):
    path = str(tmp_path / "p.json")
    MemoryStore(path).put("a", "1", {"x": 1})
    assert MemoryStore(path).get("a", "1") == {"x": 1}


def test_find_nearest_with_filter():
    s = MemoryStore()
    s.put("kc", "1", {"embedding": [1.0, 0.0], "machine_scope": ["cnc"]})
    s.put("kc", "2", {"embedding": [0.0, 1.0], "machine_scope": ["cnc"]})
    s.put("kc", "3", {"embedding": [1.0, 0.0], "machine_scope": ["loom"]})
    hits = s.find_nearest("kc", [1.0, 0.1], 5, [("machine_scope", "array_contains", "cnc")])
    assert len(hits) == 2 and hits[0][0]["embedding"] == [1.0, 0.0]


def test_models_reject_bad_records():
    with pytest.raises(ValidationError):
        InventoryItem(id="x", name="Bearing", qty=-1)
    with pytest.raises(ValidationError):
        WorkOrder(id="WO-1", machine_id="m", assignee="t", idempotency_key="k", priority="urgent")
    with pytest.raises(ValidationError):
        Technician(id="", name="x")
    assert InventoryItem(id="b", name="B", qty=5, reserved=2).remaining == 3
