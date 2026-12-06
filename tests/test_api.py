"""Console and admin APIs: auth, approvals (learning loop), admin CRUD, CSV import, metrics."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.metrics import compute_metrics, percentile
from tests.conftest import ROOT
from tests.helpers import Call, make_world


def login(client: TestClient) -> None:
    r = client.post("/api/auth/login", json={"passcode": "fixthings"})
    assert r.status_code == 200, r.text


def test_login_wrong_passcode_and_throttle(indexed_store):
    from app.api import console

    console._throttle.reset("testclient")
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        for _ in range(5):
            assert client.post("/api/auth/login", json={"passcode": "nope"}).status_code == 401
        assert client.post("/api/auth/login", json={"passcode": "fixthings"}).status_code == 429
    console._throttle.reset("testclient")


def test_open_console_skips_the_passcode(indexed_store):
    app, *_ = make_world(indexed_store, open_console=True)
    with TestClient(app) as client:
        assert client.get("/api/auth/me").json()["open"] is True
        assert client.get("/api/calls").status_code == 200  # straight in, no login
        assert client.get("/api/floor").status_code == 200


def test_login_sets_cookie_and_unlocks_console(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        login(client)
        assert client.get("/api/auth/me").json()["ok"]
        assert client.get("/api/calls").status_code == 200
        client.post("/api/auth/logout")
        assert client.get("/api/calls").status_code == 401


def test_operator_needs_pair_link_when_open_access_off(indexed_store):
    app, c, *_ = make_world(indexed_store, open_operator_access=False)
    with TestClient(app) as client:
        assert client.post("/api/session", json={}).status_code == 401
        login(client)
        link = client.post("/api/operator/link", json={"label": "Line 2"}).json()
        assert "<svg" in link["qr_svg"]
        pair = link["url"].split("?t=")[1]
        r = client.post("/api/session", json={"pair": pair})
        assert r.status_code == 200
        bad = auth.sign("wrong-secret", {"t": "pair"}, 60)
        assert client.post("/api/session", json={"pair": bad}).status_code == 401


def test_websocket_rejects_bad_token_and_foreign_origin(indexed_store):
    from starlette.websockets import WebSocketDisconnect

    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws/call?token=garbage") as ws:
                ws.receive_text()
        assert exc.value.code == 4401
        tok = client.post("/api/session", json={}).json()["token"]
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"/ws/call?token={tok}",
                                          headers={"origin": "https://evil.example"}) as ws:
                ws.receive_text()
        assert exc.value.code == 4401


def test_learning_loop_approve_makes_note_retrievable(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        with Call(client) as call:
            call.until(lambda e: e["type"] == "caption" and e["role"] == "agent")
            call.send_text("Printer A2 la nozzle block aagudhu, under extrusion")
            call.until(lambda e: e["type"] == "readback")
            call.until(lambda e: e["type"] == "turn_end")
            call.send_text("yes")
            call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
            wo_id = store.list("work_orders")[0]["id"]
            call.send_text(f"close {wo_id} wobble shim realigned the portafilter lugs")
            call.until(lambda e: e["type"] == "approval_pending")
        login(client)
        pending = client.get("/api/approvals").json()
        assert len(pending) == 1 and pending[0]["machine"] == "Printer A2"
        nid = pending[0]["id"]
        edited = client.put(f"/api/approvals/{nid}",
                            json={"draft_text": "Torx grub screw retrofit stopped the wobble."})
        assert edited.json()["draft_text"].startswith("Torx")
        r = client.post(f"/api/approvals/{nid}/approve", json={})
        assert r.json()["status"] == "approved"
        assert client.post(f"/api/approvals/{nid}/approve", json={}).status_code == 409
        assert store.get("work_orders", wo_id)["status"] == "closed"
        hits = c.retrieval.retrieve("torx grub screw retrofit wobble", "printer-a2").hits
        assert hits and hits[0].source_type == "note"


def test_reject_does_not_index(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    store.put("pending_notes", "n1", {"id": "n1", "draft_text": "zzqx unique gizmo fix",
                                      "status": "pending", "machine_id": "cnc-3",
                                      "work_order_id": "", "created_at": "2026-12-01"})
    with TestClient(app) as client:
        login(client)
        assert client.post("/api/approvals/n1/reject", json={}).json()["status"] == "rejected"
    assert not [k for k in store.list("knowledge_chunks") if k["id"] == "note-n1"]


def test_admin_crud_and_inventory_keeps_reservations(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    store.update("inventory", "noz-04", lambda d: {**d, "reserved": 2})
    with TestClient(app) as client:
        login(client)
        r = client.put("/api/admin/machines/press-9",
                       json={"name": "Press 9", "type": "hydraulic", "aliases": ["P9"]})
        assert r.status_code == 200 and r.json()["id"] == "press-9"
        assert client.put("/api/admin/inventory/x", json={"name": "X", "qty": -1}).status_code == 422
        r = client.put("/api/admin/inventory/noz-04",
                       json={"name": "0.4mm brass nozzle", "qty": 10, "reserved": 0})
        assert r.json()["reserved"] == 2  # an edit never drops live reservations
        assert client.get("/api/admin/unknown").status_code == 404
        assert client.delete("/api/admin/machines/press-9").json()["ok"]


def test_csv_import_reports_row_errors(indexed_store):
    app, _, store, *_ = make_world(indexed_store)
    csv_text = ("id,name,whatsapp_number,skills,on_shift\n"
                "ravi,Ravi,+919876500001,cnc;loom,yes\n"
                ",NoId,,,\n"
                "devi,Devi,,hydraulic,no\n")
    with TestClient(app) as client:
        login(client)
        r = client.post("/api/admin/technicians/import",
                        files={"file": ("t.csv", csv_text.encode(), "text/csv")}).json()
    assert r["imported"] == 2 and r["errors"][0]["row"] == 3
    assert store.get("technicians", "ravi")["skills"] == ["cnc", "loom"]
    assert store.get("technicians", "devi")["on_shift"] is False


def test_document_upload_indexes_and_delete_removes(indexed_store, tmp_path):
    app, c, store, *_ = make_world(indexed_store, blob_path=str(tmp_path))
    from app.adapters.blobs import LocalBlobStore

    c.blobs = LocalBlobStore(str(tmp_path))
    data = (ROOT / "data/corpus/manuals/Resin_Printer.pdf").read_bytes()
    with TestClient(app) as client:
        login(client)
        r = client.post("/api/admin/documents/upload",
                        data={"source_type": "manual", "machine_type": "resin", "title": "Resin B"},
                        files={"file": ("Resin_B.pdf", data, "application/pdf")}).json()
        assert r["status"] == "indexed" and r["chunks"] > 10
        bad = client.post("/api/admin/documents/upload", data={"source_type": "manual"},
                          files={"file": ("x.pdf", b"not a pdf", "application/pdf")}).json()
        assert bad["status"] == "failed" and bad["error"]
        assert client.post(f"/api/admin/documents/{r['id']}/reindex").json()["status"] == "indexed"
        removed = client.delete(f"/api/admin/documents/{r['id']}").json()
        assert removed["chunks_removed"] == r["chunks"]
    assert not store.list("knowledge_chunks", where=[("doc_id", "==", r["id"])])


def test_runtime_settings_validated_and_applied(indexed_store):
    app, c, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        login(client)
        assert client.put("/api/admin/settings/runtime",
                          json={"retrieval_min_score": 5}).status_code == 422
        assert client.put("/api/admin/settings/runtime", json={"secret": 1}).status_code == 422
        r = client.put("/api/admin/settings/runtime",
                       json={"downtime_escalation_minutes": 30, "retrieval_min_score": 0.9})
        assert r.json()["downtime_escalation_minutes"] == 30
    assert c.retrieval.min_score == 0.9
    assert c.retrieval.retrieve("spindle vibration", "cnc-3").status == "no_verified_fix"


def test_floor_board_reports_machine_states(indexed_store):
    from app.tools.work_orders import create_work_order

    app, c, store, *_ = make_world(indexed_store)
    create_work_order(store, machine_id="printer-a1", priority="high", assignee="arjun",
                      description="nozzle clog", idempotency_key="f1")
    with TestClient(app) as client:
        assert client.get("/api/floor").status_code == 401
        login(client)
        data = client.get("/api/floor").json()
    m1 = next(m for m in data["machines"] if m["machine_id"] == "printer-a1")
    assert m1["state"] == "down" and m1["open_jobs"] == 1 and m1["assignee"] == "Arjun"
    assert data["counts"]["down"] >= 1
    assert all(m["state"] in ("running", "job_open", "down") for m in data["machines"])


def test_metrics_math():
    assert percentile([], 50) is None
    assert percentile([100, 200, 300, 400], 50) == 200
    assert percentile(list(range(1, 101)), 95) == 95
    sessions = [
        {"status": "ended", "outcome": "completed", "latencies_ms": [800, 900],
         "retrieval_status": "ok", "escalations": [], "started_at": "2026-12-01T10:00:00",
         "duration_s": 120, "cost_inr": 4.0},
        {"status": "ended", "outcome": "escalated", "latencies_ms": [1500],
         "retrieval_status": "no_verified_fix", "escalations": ["ESC-1"], "hazard": True,
         "started_at": "2026-12-02T10:00:00", "duration_s": 60, "cost_inr": None},
    ]
    m = compute_metrics(sessions)
    assert m["ttfa_p50_ms"] == 900 and m["ttfa_p95_ms"] == 1500
    assert m["completion_rate"] == 0.5 and m["source_hit_rate"] == 0.5
    assert m["escalations"] == 1 and m["hazard_calls"] == 1
    assert m["avg_cost_inr"] == 4.0 and m["outcomes"] == {"completed": 1, "escalated": 1}


def test_metrics_endpoint_after_a_call(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        with Call(client) as call:
            call.until(lambda e: e["type"] == "turn_end")
            call.send(type="end")
            call.until(lambda e: e["type"] == "call_ended")
        login(client)
        m = client.get("/api/metrics").json()
        assert m["sessions"] == 1 and m["outcomes"] == {"abandoned": 1}
        calls = client.get("/api/calls").json()
        assert calls[0]["id"] == call.session["sid"]
        assert client.get(f"/api/calls/{call.session['sid']}").json()["transcript"]
