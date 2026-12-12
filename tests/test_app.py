"""End-to-end API tests on an isolated SQLite DB.

Each test run gets a fresh temp DB via the SHOPFLOOR_DB env var, set BEFORE the
app module is imported so startup seeds into the temp file.
"""
import importlib
import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["SHOPFLOOR_DB"] = tmp.name
    os.environ["SHOPFLOOR_DISABLE_EMBED"] = "1"  # force TF-IDF for determinism
    os.environ["SHOPFLOOR_DISABLE_DOTENV"] = "1"  # never use real keys in tests
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["TELEGRAM_BOT_TOKEN"] = ""
    # Reload app fresh so it binds to the temp DB.
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]
    main = importlib.import_module("app.main")
    importlib.reload(main)
    with TestClient(main.app) as c:
        yield c
    # Close the module-level SQLite connection so Windows can delete the file.
    try:
        main.conn.close()
    except Exception:
        pass
    try:
        os.unlink(tmp.name)
    except PermissionError:
        pass


# ---- Task 1: seed ----------------------------------------------------------
def test_health_and_seed(client):
    r = client.get("/health").json()
    assert r["status"] == "ok"
    assert r["counts"]["machines"] == 12
    assert r["counts"]["tickets"] >= 10
    machines = client.get("/machines").json()
    assert any(m["id"] == "CNC-3" for m in machines)


# ---- Task 2: retrieval returns a source ------------------------------------
def test_diagnose_returns_sourced_fix(client):
    r = client.post("/diagnose", json={
        "transcript": "Anna, CNC 3 la spindle la vibration sound varudhu, coolant um leak aagudhu",
        "confidence": 0.95,
    }).json()
    assert r["action"] == "diagnose"
    assert r["sources"], "must cite at least one source"
    top = r["sources"][0]["source"]
    assert "2026-03-12" in top or "CNC-3" in top  # the 12 March ticket
    assert "41" in r["reply"]            # manual page cited
    assert "bearing" in r["reply"].lower()


# ---- Task 3: escalation ----------------------------------------------------
def test_danger_escalates_without_draft(client):
    r = client.post("/diagnose", json={
        "transcript": "CNC 6 panel la smoke varudhu, spark adikkudhu",
        "confidence": 0.9,
    }).json()
    assert r["action"] == "escalate"
    assert r.get("session_id") is None
    assert client.get("/workorders").json() == []  # nothing filed


# ---- Task 3: disambiguation ------------------------------------------------
def test_low_confidence_asks_instead_of_guessing(client):
    r = client.post("/diagnose", json={
        "transcript": "Anna CNC la vibration sound varudhu",
        "confidence": 0.4,
    }).json()
    assert r["action"] == "clarify"
    assert "CNC" in r["question"]
    assert len(r["candidates"]) >= 2


# ---- Task 4: no write before confirm, then commit reserves + notifies ------
def test_no_write_before_confirm_then_commit(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 la spindle vibration, coolant leak",
        "confidence": 0.95,
    }).json()
    sid = d["session_id"]

    before = client.get("/inventory").json()
    brg_before = next(p for p in before if p["sku"] == "BRG-6205")["stock"]
    assert client.get("/workorders").json() == []  # draft only, no write

    # correction changes priority
    c = client.post("/correct", json={"session_id": sid,
                                       "correction": "Illa, medium priority"}).json()
    assert c["draft"]["priority"] == "medium"

    done = client.post("/confirm", json={
        "session_id": sid, "digest": c["digest"],
    }).json()
    assert done["action"] == "committed"
    assert done["work_order"]["priority"] == "medium"
    assert [a["step"] for a in done["actions"]] == [
        "work_order", "reservation", "notification"
    ]

    wos = client.get("/workorders").json()
    assert len(wos) == 1
    after = client.get("/inventory").json()
    brg_after = next(p for p in after if p["sku"] == "BRG-6205")["stock"]
    assert brg_after == brg_before - 1          # part reserved
    assert client.get("/whatsapp").json()       # technician notified


def test_confirm_is_idempotent_and_session_is_consumed(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    sid = d["session_id"]
    readback = client.post("/draft", json={"session_id": sid}).json()
    before = next(p for p in client.get("/inventory").json()
                  if p["sku"] == "BRG-6205")["stock"]

    payload = {"session_id": sid, "digest": readback["digest"]}
    first = client.post("/confirm", json=payload).json()
    # A lost-response retry replays the stored result instead of double-writing.
    again = client.post("/confirm", json=payload).json()
    assert first["action"] == "committed"
    assert again["idempotent_replay"] is True
    assert again["work_order"]["id"] == first["work_order"]["id"]
    assert len(client.get("/workorders").json()) == 1
    after = next(p for p in client.get("/inventory").json()
                 if p["sku"] == "BRG-6205")["stock"]
    assert after == before - 1

    # Without the digest there is no proof of which read-back was confirmed.
    no_digest = client.post("/confirm", json={"session_id": sid})
    assert no_digest.status_code == 404


# ---- Task 5: learning loop -------------------------------------------------
def test_knowledge_only_retrievable_after_approval(client):
    symptom_query = "LOOM 1 la motor bearing hot aagudhu getting warm"
    # unique fix not present in seed data
    submit = client.post("/knowledge/submit", json={
        "machine_id": "LOOM-1",
        "symptom": "motor bearing overheating",
        "what_worked": "Regreased the zmxmotor bearing and it stopped overheating",
        "parts_used": "",
    }).json()
    kid = submit["knowledge_id"]

    pre = client.post("/diagnose", json={"transcript": symptom_query,
                                         "confidence": 0.95}).json()
    pre_sources = " ".join(s["source"] for s in pre.get("sources", []))
    assert "Approved knowledge" not in pre_sources

    client.post("/knowledge/approve", json={"knowledge_id": kid})

    post = client.post("/diagnose", json={"transcript": symptom_query,
                                          "confidence": 0.95}).json()
    post_sources = " ".join(s["source"] for s in post.get("sources", []))
    assert "Approved knowledge" in post_sources


# ---- Server-side read-back gate --------------------------------------------
def test_confirm_requires_current_readback(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    sid = d["session_id"]

    missing = client.post("/confirm", json={"session_id": sid})
    assert missing.status_code == 409
    assert missing.json()["detail"]["error"] == "readback_required"

    readback = client.post("/draft", json={"session_id": sid}).json()
    assert readback["readback_issued"] is True
    assert readback["digest"]

    corrected = client.post("/correct", json={
        "session_id": sid, "correction": "Illa, medium priority",
    }).json()
    stale = client.post("/confirm", json={
        "session_id": sid, "digest": readback["digest"],
    })
    assert stale.status_code == 409
    assert stale.json()["detail"]["error"] == "stale_confirmation"

    done = client.post("/confirm", json={
        "session_id": sid, "digest": corrected["digest"],
    })
    assert done.json()["action"] == "committed"


def test_confirm_rejects_arguments_that_do_not_match_readback(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    readback = client.post("/draft", json={"session_id": d["session_id"]}).json()
    r = client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
        "priority": "critical",
    })
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "draft_mismatch"
    assert client.get("/workorders").json() == []


# ---- Honest retrieval refusal ----------------------------------------------
@pytest.mark.parametrize("transcript", [
    "CNC 3 la office lunch menu enna",
    "CNC 3 cricket match score enna",
    "CNC 3 la completely unknown zorblaxian issue",
])
def test_unrelated_same_machine_query_does_not_invent_a_fix(client, transcript):
    r = client.post("/diagnose", json={
        "transcript": transcript, "confidence": 0.95,
    }).json()
    assert r["action"] == "none"
    assert r["reason"] == "no_verified_fix"
    assert r["sources"] == []
    assert r.get("session_id") is None
    assert client.get("/workorders").json() == []


# ---- Spoken machine ids -----------------------------------------------------
@pytest.mark.parametrize("transcript", [
    "C N C three la spindle vibration varudhu",
    "cnc munu la spindle vibration varudhu",
    "see en see three la spindle vibration varudhu",
])
def test_spoken_machine_numbers_resolve(client, transcript):
    r = client.post("/diagnose", json={
        "transcript": transcript, "confidence": 0.95,
    }).json()
    assert r["action"] == "diagnose"
    assert r["suggested_draft"]["machine_id"] == "CNC-3"


# ---- Hazard latching after a draft -----------------------------------------
def test_hazard_after_draft_latches_and_blocks_commit(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    sid = d["session_id"]
    readback = client.post("/draft", json={"session_id": sid}).json()

    hazard = client.post("/correct", json={
        "session_id": sid,
        "correction": "Wait, panel la smoke varudhu spark adikkudhu",
    }).json()
    assert hazard["action"] == "escalate"
    assert hazard["writes_blocked"] is True
    assert hazard["escalation"]["supervisor_notification"]["recipient_name"] == \
        "Duty Supervisor"

    records = client.get("/escalations").json()
    assert len(records) == 1
    assert records[0]["machine_id"] == "CNC-3"
    assert any(m["recipient_name"] == "Duty Supervisor"
               for m in client.get("/whatsapp").json())

    blocked = client.post("/confirm", json={
        "session_id": sid, "digest": readback["digest"],
    })
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["error"] == "hazard_active"
    assert client.get("/workorders").json() == []

    # The same session cannot be reset into a harmless-looking new draft.
    rediagnose = client.post("/diagnose", json={
        "session_id": sid,
        "transcript": "CNC 3 spindle vibration coolant leak",
        "confidence": 0.95,
    })
    assert rediagnose.status_code == 409
    assert rediagnose.json()["detail"]["error"] == "hazard_active"


# ---- Honest inventory outcomes ---------------------------------------------
def test_out_of_stock_part_is_not_reported_as_reserved(client):
    import app.main as main

    main.conn.execute("UPDATE parts SET stock=0 WHERE sku='BRG-6205'")
    main.conn.commit()
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    readback = client.post("/draft", json={"session_id": d["session_id"]}).json()
    done = client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
    }).json()

    assert done["reservation"] is None
    reservation_action = next(a for a in done["actions"]
                              if a["step"] == "reservation")
    assert reservation_action["status"] == "skipped"
    assert "out of stock" in reservation_action["label"]
    assert "reserve aagala" in done["reply"]


def test_repeat_report_on_long_down_machine_with_open_work_order(client):
    import app.main as main

    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    readback = client.post("/draft", json={"session_id": d["session_id"]}).json()
    done = client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
    }).json()
    assert done["action"] == "committed"

    main.conn.execute(
        "UPDATE machines SET down_since='2020-01-01T00:00:00' WHERE id='CNC-3'"
    )
    main.conn.commit()
    again = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    assert again["action"] == "diagnose"


# ---- Platform: stateless sessions ------------------------------------------
def test_session_survives_app_worker_reload(client):
    import app.main as main

    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    sid = d["session_id"]

    reloaded = importlib.reload(main)
    with TestClient(reloaded.app) as other_worker:
        r = other_worker.post("/draft", json={"session_id": sid})
        assert r.status_code == 200
        assert r.json()["readback_issued"] is True


# ---- Platform: voice confirmation evidence --------------------------------
def test_negative_spoken_words_never_confirm(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    readback = client.post("/draft", json={"session_id": d["session_id"]}).json()
    r = client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
        "via": "voice", "operator_words": "illa, medium priority",
    })
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "operator_did_not_agree"
    assert client.get("/workorders").json() == []

    ok = client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
        "via": "voice", "operator_words": "aamaam",
    })
    assert ok.json()["action"] == "committed"


# ---- Platform: knowledge gaps ----------------------------------------------
def test_refusal_creates_resolvable_knowledge_gap(client):
    client.post("/diagnose", json={
        "transcript": "CNC 3 office lunch menu enna", "confidence": 0.95,
    }).json()
    gaps = client.get("/knowledge/gaps").json()
    gap = next(g for g in gaps if "lunch" in g["query"])
    assert gap["resolved"] == 0
    client.post(f"/knowledge/gaps/{gap['id']}/resolve")
    after = client.get("/knowledge/gaps").json()
    assert next(g for g in after if g["id"] == gap["id"])["resolved"] == 1


# ---- Platform: metrics and call summaries ----------------------------------
def test_metrics_and_calls_are_computed_from_real_events(client):
    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration coolant leak", "confidence": 0.95,
    }).json()
    readback = client.post("/draft", json={"session_id": d["session_id"]}).json()
    client.post("/confirm", json={
        "session_id": d["session_id"], "digest": readback["digest"],
    })
    m = client.get("/metrics").json()
    assert m["sessions"] == 1
    assert m["work_orders_filed"] == 1
    assert m["completion_rate"] == 1.0
    assert m["time_to_work_order_p50_s"] is not None
    assert m["reply_samples"] >= 1
    assert m["cost_formula"]
    calls = client.get("/calls").json()
    assert {c["event"] for c in calls} >= {"diagnose", "commit"}
    assert any(c["sources"] for c in calls if c["event"] == "diagnose")


# ---- Platform: bring-your-own plant data -----------------------------------
def test_ingest_ticket_csv_reindexes_replaces_and_deletes(client):
    csv = (
        "ticket_id,date,machine,symptom,fix,parts_used\n"
        "T-99,15/03/2026,CNC 3,spindle vibration,"
        "Replaced spindle bearing 6205,BRG-6205\n"
    )
    for _ in range(2):
        r = client.post(
            "/ingest/upload",
            files={"file": ("uploaded.csv", csv.encode(), "text/csv")},
            data={"kind": "ticket"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["chunks"] == 1

    docs = client.get("/ingest/documents").json()
    assert docs[0]["filename"] == "uploaded.csv"
    assert docs[0]["chunks"] == 1

    d = client.post("/diagnose", json={
        "transcript": "CNC 3 spindle vibration", "confidence": 0.95,
    }).json()
    assert any("uploaded.csv" in s["source"] for s in d["sources"])

    deleted = client.delete("/ingest/documents", params={"filename": "uploaded.csv"})
    assert deleted.json()["deleted_chunks"] == 1
    assert client.get("/ingest/documents").json() == []


def test_ingest_whatsapp_chat_export(client):
    chat = (
        "12/03/2026, 10:30 - Murugan: CNC 3 spindle vibration la bearing dhaan problem\n"
        "12/03/2026, 10:31 - Murugan: 6205 bearing replace pannunga\n"
    )
    r = client.post(
        "/ingest/upload",
        files={"file": ("repairs.txt", chat.encode(), "text/plain")},
        data={"kind": "chat", "machine_id": "CNC-3"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["chunks"] == 1


# ---- Platform: QR + console -------------------------------------------------
def test_machine_qr_and_console_are_served(client):
    svg = client.get("/qr/CNC-3.svg")
    assert svg.status_code == 200
    assert "<svg" in svg.text
    sheet = client.get("/qr/sheet").text
    assert "CNC-3" in sheet and "<img" in sheet
    entry = client.get("/m/CNC-3").text
    assert "ShopFloor Voice" in entry
    console = client.get("/console").text
    assert "Supervisor console" in console
    assert client.get("/static/console.js").status_code == 200
    assert client.get("/static/console.css").status_code == 200


# ---- Platform: reproducible evaluation -------------------------------------
def test_eval_report_passes_quality_bar(client):
    import app.main as main
    from app.eval import run_eval

    report = run_eval(main.retriever).payload
    assert report["total"] >= 30
    assert report["negatives"] >= 15
    assert report["hit_at_3"] >= 0.9
    assert report["refusal_rate"] == 1.0
    assert report["machine_accuracy"] == 1.0
    assert report["unsafe_misses"] == 0
    assert report["false_alarms"] == 0


# ---- Platform: Gemini audio with deterministic fallback --------------------
def test_audio_without_gemini_returns_fallback(client):
    r = client.post(
        "/diagnose/audio",
        files={"file": ("fault.webm", b"\x00" * 200, "audio/webm")},
    )
    assert r.status_code == 503
    assert r.json()["detail"]["error"] == "gemini_unavailable"


def test_audio_understanding_feeds_the_same_gated_flow(client):
    import app.main as main
    from app.gemini import Understanding, Usage

    class FakeGemini:
        available = True
        name = "gemini:test"
        usage = Usage(tokens_in=12, tokens_out=8)

        def understand_audio(self, audio, mime_type, machine_ids):
            return Understanding(
                transcript="CNC three spindle vibration varudhu",
                machine_id="CNC-3", symptoms=["vibration"], danger=[],
                priority="high", confidence=0.93,
                usage=Usage(tokens_in=12, tokens_out=8),
            )

        def grounded_answer(self, question, sources):
            return "Spindle bearing check pannunga", [0]

    old_retriever = main.retriever.gemini
    old_global = main.gemini
    main.retriever.gemini = FakeGemini()
    main.gemini = main.retriever.gemini
    try:
        r = client.post(
            "/diagnose/audio",
            files={"file": ("fault.webm", b"\x00" * 200, "audio/webm")},
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["action"] == "diagnose"
        assert data["transcript"] == "CNC three spindle vibration varudhu"
        assert data["suggested_draft"]["machine_id"] == "CNC-3"
        assert data["reply_backend"] == "gemini"
        assert "Source:" in data["reply"]
    finally:
        main.retriever.gemini = old_retriever
        main.gemini = old_global


def test_qr_machine_override_skips_confidence_clarification(client):
    r = client.post("/diagnose", json={
        "transcript": "spindle vibration sound varudhu",
        "confidence": 0.2,
        "machine_id": "CNC-3",
    }).json()
    assert r["action"] == "diagnose"
    assert r["suggested_draft"]["machine_id"] == "CNC-3"
