"""Lookup tools: list machines (short), machine status, service history, who + contact."""

from app.domain.models import Machine, Technician, now_iso
from app.domain.store import MemoryStore
from app.tools.lookups import list_machines, machine_state, machine_status, service_history
from app.tools.work_orders import create_work_order


def world():
    s = MemoryStore()
    for i in (1, 3, 5, 8):
        s.put("machines", f"cnc-{i}", Machine(id=f"cnc-{i}", name=f"CNC {i}", type="cnc").to_doc())
    for i in (1, 2):
        s.put("machines", f"loom-{i}", Machine(id=f"loom-{i}", name=f"Loom {i}", type="loom").to_doc())
    s.put("technicians", "murugan",
          Technician(id="murugan", name="Murugan", whatsapp_number="+919876500001",
                     skills=["cnc"]).to_doc())
    return s


def test_list_machines_is_short_and_counts_the_rest():
    s = world()
    r = list_machines(s, limit=3)
    assert len(r["shown"]) == 3 and r["total"] == 6 and r["more"] == 3
    assert "cnc" in r["types"] and "loom" in r["types"]
    assert "do not list everything" in r["instruction"]


def test_list_machines_filter_by_type_and_name():
    s = world()
    assert {m["machine_id"] for m in list_machines(s, "loom")["shown"]} == {"loom-1", "loom-2"}
    assert list_machines(s, "CNC 8")["shown"][0]["machine_id"] == "cnc-8"


def test_machine_state_tracks_open_jobs():
    s = world()
    assert machine_state(s, "cnc-3") == "running"
    create_work_order(s, machine_id="cnc-3", priority="low", assignee="murugan",
                      description="noise", idempotency_key="k1")
    assert machine_state(s, "cnc-3") == "job_open"
    create_work_order(s, machine_id="cnc-3", priority="high", assignee="murugan",
                      description="vibration", idempotency_key="k2")
    assert machine_state(s, "cnc-3") == "down"


def test_machine_status_shows_open_jobs_and_who():
    s = world()
    create_work_order(s, machine_id="cnc-3", priority="high", assignee="murugan",
                      description="spindle vibration", idempotency_key="k1")
    st = machine_status(s, "cnc-3")
    assert st["state"] == "down" and len(st["open_jobs"]) == 1
    job = st["open_jobs"][0]
    assert job["assignee"] == "Murugan" and job["contact"] == "+919876500001"
    assert job["priority"] == "high" and job["wo_id"].startswith("WO-")


def test_machine_status_reports_last_repair_from_closed_order():
    s = world()
    wo = create_work_order(s, machine_id="cnc-5", priority="low", assignee="murugan",
                           description="belt change", idempotency_key="k1")
    s.update("work_orders", wo["id"],
             lambda d: {**d, "status": "closed", "updated_at": now_iso()})
    st = machine_status(s, "cnc-5")
    assert st["state"] == "running" and not st["open_jobs"]
    assert st["last_repair"]["who"] == "Murugan" and "belt" in st["last_repair"]["what"]


def test_machine_status_unknown():
    assert machine_status(world(), "nope")["error"] == "not_found"


def test_service_history_newest_first_and_capped():
    s = world()
    for i, (pr, desc) in enumerate([("low", "first"), ("low", "second"), ("high", "third")]):
        wo = create_work_order(s, machine_id="cnc-3", priority=pr, assignee="murugan",
                               description=desc, idempotency_key=f"k{i}")
        s.update("work_orders", wo["id"],
                 lambda d, day=f"2026-03-0{i + 1}": {**d, "created_at": f"{day}T10:00:00"})
    s.put("knowledge_chunks", "t1", {"id": "t1", "doc_id": "d", "source_type": "ticket",
          "source_ref": "TKT-9", "machine_id": "cnc-3", "date": "2026-02-01", "page": None,
          "title": "", "text": "Old coolant leak fixed", "embedding": [0.0]})
    h = service_history(s, "cnc-3", limit=2)
    assert h["count"] == 4 and len(h["events"]) == 2 and h["more"] == 2
    assert h["events"][0]["what"] == "third" and h["events"][0]["who"] == "Murugan"
    assert h["events"][0]["date"] >= h["events"][1]["date"]
