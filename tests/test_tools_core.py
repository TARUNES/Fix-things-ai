import threading

import pytest

from app.domain.models import InventoryItem, Machine, Technician
from app.domain.store import MemoryStore
from app.tools.machines import resolve_machine
from app.tools.work_orders import UnknownReference, create_work_order, reserve_spare


@pytest.fixture
def store():
    s = MemoryStore()
    for mid, name, aliases in [
        ("cnc-3", "CNC 3", ["CNC-3", "seeyen moonu"]),
        ("cnc-8", "CNC 8", ["CNC-8", "seeyen ettu"]),
        ("hyd-1", "Hydraulic Press 1", ["hyd 1"]),
    ]:
        s.put("machines", mid, Machine(id=mid, name=name, type=mid.split("-")[0],
                                        aliases=aliases).to_doc())
    s.put("technicians", "murugan", Technician(id="murugan", name="Murugan",
                                               skills=["cnc"]).to_doc())
    s.put("inventory", "brg-7010", InventoryItem(id="brg-7010", name="Bearing 7010", qty=2).to_doc())
    return s


def test_machine_resolution(store):
    machines = store.list("machines")
    assert resolve_machine("CNC 3", machines).machine["id"] == "cnc-3"
    assert resolve_machine("seeyen moonu", machines).machine["id"] == "cnc-3"
    assert resolve_machine("see en see ettu", machines).machine["id"] == "cnc-8"
    assert resolve_machine("CNC 3 ah", machines).machine["id"] == "cnc-3"
    # how browser speech recognition tends to write it
    assert resolve_machine("see and see three", machines).machine["id"] == "cnc-3"
    assert resolve_machine("C N C 8", machines).machine["id"] == "cnc-8"


def test_ambiguous_returns_two_candidates_not_a_guess(store):
    r = resolve_machine("CNC", store.list("machines"))
    assert r.status == "ambiguous"
    assert {c["id"] for c in r.candidates} == {"cnc-3", "cnc-8"}
    assert r.machine is None and "ah" in r.question


def test_unknown_machine(store):
    assert resolve_machine("submarine", store.list("machines")).status == "not_found"


def test_work_order_idempotent(store):
    kw = dict(machine_id="cnc-3", priority="medium", assignee="murugan",
              description="vibration", idempotency_key="k1")
    a = create_work_order(store, **kw)
    b = create_work_order(store, **kw)
    assert a["id"] == b["id"] == "WO-1000"
    assert b["duplicate"] is True
    assert len(store.list("work_orders")) == 1
    c = create_work_order(store, **{**kw, "idempotency_key": "k2"})
    assert c["id"] == "WO-1001"


def test_work_order_idempotent_under_concurrency(store):
    ids = []

    def go():
        ids.append(create_work_order(store, machine_id="cnc-3", priority="low",
                                     assignee="murugan", description="x",
                                     idempotency_key="same")["id"])

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(ids)) == 1 and len(store.list("work_orders")) == 1


def test_work_order_rejects_unknown_refs(store):
    with pytest.raises(UnknownReference):
        create_work_order(store, machine_id="nope", priority="low", assignee="murugan",
                          description="", idempotency_key="z")


def test_reserve_spare_and_out_of_stock(store):
    wo = create_work_order(store, machine_id="cnc-3", priority="low", assignee="murugan",
                           description="", idempotency_key="r1")["id"]
    ok = reserve_spare(store, part_id="brg-7010", qty=1, wo_id=wo)
    assert ok["reserved"] and ok["remaining"] == 1
    again = reserve_spare(store, part_id="brg-7010", qty=1, wo_id=wo)  # retry is a no-op
    assert again["duplicate"] and store.get("inventory", "brg-7010")["reserved"] == 1
    wo2 = create_work_order(store, machine_id="cnc-3", priority="low", assignee="murugan",
                            description="", idempotency_key="r2")["id"]
    short = reserve_spare(store, part_id="brg-7010", qty=5, wo_id=wo2)
    assert short["reserved"] is False and short["remaining"] == 1


def test_reservations_never_oversell(store):
    wos = [create_work_order(store, machine_id="cnc-3", priority="low", assignee="murugan",
                             description="", idempotency_key=f"c{i}")["id"] for i in range(6)]
    results = []
    ts = [threading.Thread(target=lambda w=w: results.append(
        reserve_spare(store, part_id="brg-7010", qty=1, wo_id=w))) for w in wos]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(1 for r in results if r["reserved"]) == 2
    assert store.get("inventory", "brg-7010")["reserved"] == 2
