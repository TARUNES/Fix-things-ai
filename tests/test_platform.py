"""Close-out, KPIs, dashboard APIs and production hardening."""
import dataclasses
import logging
from datetime import datetime

import pytest


def _file_work_order(client, transcript="CNC 3 spindle vibration coolant leak"):
    d = client.post("/diagnose", json={"transcript": transcript, "confidence": 0.95}).json()
    rb = client.post("/draft", json={"session_id": d["session_id"]}).json()
    done = client.post("/confirm", json={"session_id": d["session_id"], "digest": rb["digest"]})
    assert done.status_code == 200, done.text
    return done.json()


# ---------------------------------------------------------------------------
# Close-out and learning loop
# ---------------------------------------------------------------------------
def test_close_marks_resolved_and_queues_note(fresh):
    wo = _file_work_order(fresh.client)["work_order"]
    r = fresh.client.post(f"/workorders/{wo['id']}/close",
                          json={"what_worked": "Replaced zqbearing and the vibration stopped"})
    assert r.status_code == 200, r.text
    row = next(w for w in fresh.client.get("/workorders").json() if w["id"] == wo["id"])
    assert row["status"] == "resolved" and row["resolved_at"]
    machine = next(m for m in fresh.client.get("/machines").json() if m["id"] == "CNC-3")
    assert machine["status"] == "running"
    again = fresh.client.post(f"/workorders/{wo['id']}/close", json={"what_worked": "x"})
    assert again.status_code == 409


def test_approved_note_is_retrievable_rejected_is_not(fresh):
    wo1 = _file_work_order(fresh.client)["work_order"]
    k1 = fresh.client.post(f"/workorders/{wo1['id']}/close",
                           json={"what_worked": "Tightened the qwxlocknut on the spindle"}).json()
    fresh.client.post("/knowledge/reject", json={"knowledge_id": k1["knowledge_id"],
                                                  "reason": "not verified"})
    q = {"transcript": "CNC 3 spindle qwxlocknut loose", "confidence": 0.95}
    srcs = " ".join(s["source"] for s in fresh.client.post("/diagnose", json=q).json()
                    .get("sources", []))
    assert "Approved knowledge" not in srcs

    wo2 = _file_work_order(fresh.client)["work_order"]
    k2 = fresh.client.post(f"/workorders/{wo2['id']}/close",
                           json={"what_worked": "Tightened the qwxlocknut on the spindle"}).json()
    fresh.client.post("/knowledge/approve", json={"knowledge_id": k2["knowledge_id"]})
    srcs = " ".join(s["source"] for s in fresh.client.post("/diagnose", json=q).json()
                    .get("sources", []))
    assert "Approved knowledge" in srcs
    statuses = {k["id"]: k["status"] for k in fresh.client.get("/knowledge").json()}
    assert statuses[k1["knowledge_id"]] == "rejected"
    assert statuses[k2["knowledge_id"]] == "approved"


# ---------------------------------------------------------------------------
# KPIs from the problem statement
# ---------------------------------------------------------------------------
def test_kpi_math_on_fixed_fixture(fresh):
    from app import metrics

    conn = fresh.service.conn
    rows = [
        # created, resolved, machine, symptom, source
        ("2026-12-01T08:00:00", "2026-12-01T09:00:00", "CNC-3", "vibration, spindle", "ticket"),
        ("2026-12-05T08:00:00", "2026-12-05T08:30:00", "CNC-3", "vibration", "ticket"),
        ("2026-12-06T10:00:00", None, "PUMP-1", "leak", ""),
    ]
    for created, resolved, machine, symptom, source in rows:
        conn.execute(
            "INSERT INTO work_orders (created_at, resolved_at, machine_id, symptom, priority, "
            "status, plant_id, source) VALUES (?,?,?,?,'high',?, 'HOSUR', ?)",
            (created, resolved, machine, symptom, "resolved" if resolved else "open", source))
    conn.commit()
    k = metrics.kpis(conn, now=datetime(2026, 12, 6, 11, 0, 0))
    assert k["mttr_minutes"] == 45.0  # (60 + 30) / 2
    # CNC-3 is line A (60 + 30 min); PUMP-1 is line A too and still open (60 min)
    assert k["downtime_minutes_month"] == 150.0
    assert k["repeat_fault_rate"] == round(1 / 3, 3)  # the 5 Dec CNC-3 vibration repeat
    assert k["cited_resolution_rate"] == round(2 / 3, 3)
    assert k["open_work_orders"] == 1


def test_repeat_fault_rate_window():
    from app.metrics import repeat_fault_rate

    wos = [
        {"created_at": "2026-01-01T00:00:00", "machine_id": "CNC-1", "symptom": "leak"},
        {"created_at": "2026-03-01T00:00:00", "machine_id": "CNC-1", "symptom": "leak"},
        {"created_at": "2026-03-10T00:00:00", "machine_id": "CNC-1", "symptom": "leak, sound"},
        {"created_at": "2026-03-11T00:00:00", "machine_id": "CNC-2", "symptom": "leak"},
    ]
    assert repeat_fault_rate(wos) == 0.25  # only the 10 March one repeats within 30 days
    assert repeat_fault_rate([]) is None


def test_kpis_endpoint_and_live_metrics(fresh):
    _file_work_order(fresh.client)
    k = fresh.client.get("/api/kpis").json()
    for key in ("mttr_minutes", "downtime_minutes_month", "repeat_fault_rate",
                "resolved_at_machine_rate", "cited_resolution_rate", "sessions_per_shift",
                "reply_p50_ms", "first_audio_p50_ms", "language_mix", "trend", "definitions",
                "live_calls"):
        assert key in k
    assert k["work_orders"] == 1 and k["resolved_at_machine_rate"] == 1.0
    assert k["cited_resolution_rate"] == 1.0
    assert len(k["trend"]) == 14


def test_escalation_ack_and_sse(fresh):
    fresh.client.post("/diagnose", json={"transcript": "CNC 6 panel la smoke varudhu",
                                         "confidence": 0.9})
    esc = fresh.client.get("/escalations").json()[0]
    r = fresh.client.post(f"/api/escalations/{esc['id']}/ack")
    assert r.status_code == 200
    assert fresh.client.get("/escalations").json()[0]["status"] == "acknowledged"
    body = fresh.client.get("/api/events?once=1").text
    assert "event: escalation_status" in body and "event: escalation_ack" in body
    assert fresh.client.post("/api/escalations/9999/ack").status_code == 404


def test_http_chat_call_summary(fresh):
    done = _file_work_order(fresh.client)
    s = fresh.client.get(f"/api/calls/{done['session_id']}/summary").json()
    assert s["sources"] and s["actions"] and s["work_orders"]
    assert fresh.client.get("/api/calls/nosuchcall/summary").status_code == 404


# ---------------------------------------------------------------------------
# Hardening
# ---------------------------------------------------------------------------
def test_security_headers(fresh):
    for path in ("/", "/console", "/health"):
        h = fresh.client.get(path).headers
        assert "script-src 'self'" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert "microphone=(self)" in h["permissions-policy"]


def test_rate_limit_returns_429(fresh):
    from app.observability import RateLimiter

    fresh.main.limiter = RateLimiter(3)
    codes = [fresh.client.post("/diagnose", json={"transcript": "CNC 3 spindle vibration"})
             .status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    assert fresh.client.get("/health").status_code == 200  # reads are not limited


def test_prod_settings_require_a_real_secret():
    from app.settings import DEV_SESSION_SECRET, Settings

    prod = dataclasses.replace(Settings(), app_env="prod", session_secret=DEV_SESSION_SECRET)
    assert any("SESSION_SECRET" in p for p in prod.validate())
    ok = dataclasses.replace(prod, session_secret="x" * 32)
    assert ok.validate() == []
    assert Settings().resolved_live_api_version() == "v1beta"
    assert Settings().live_models()[0]


def test_log_redaction():
    from app.observability import JsonFormatter, redact

    assert "secret123" not in redact("token=secret123 next")
    assert "AQ.FakeKeyabcdefghijklmnopqrstu" not in redact("key AQ.FakeKeyabcdefghijklmnopqrstu")
    record = logging.LogRecord("shopfloor", logging.INFO, "x", 1,
                               "api_key: AIzaSyA1234567890abcdefghijk", None, None)
    assert "AIza" not in JsonFormatter().format(record)


def test_health_and_readiness(fresh):
    assert fresh.client.get("/healthz").json() == {"status": "ok"}
    ready = fresh.client.get("/readyz").json()
    assert ready["status"] == "ready" and ready["documents"] > 0
    h = fresh.client.get("/health").json()
    assert h["live"]["backend"] == "scripted"
    assert set(h["languages"]) == {"ta", "hi", "en", "te", "kn", "ml"}


@pytest.mark.parametrize("scenario_id", ["normal", "hindi", "english", "telugu", "kannada",
                                         "malayalam", "noisy", "gap", "danger"])
def test_every_demo_scenario_completes_over_http(fresh, scenario_id):
    s = next(x for x in fresh.client.get("/demo/scenarios").json() if x["id"] == scenario_id)
    r = fresh.client.post("/diagnose", json={"transcript": s["transcript"],
                                             "confidence": s["confidence"],
                                             "language": s["lang"]}).json()
    expected = {"fix": "diagnose", "clarify": "clarify", "gap": "none", "hazard": "escalate"}
    assert r["action"] == expected[s["expect"]], r
    if r["action"] == "diagnose":
        sid = r["session_id"]
        if s.get("correction"):
            rb = fresh.client.post("/correct", json={"session_id": sid,
                                                     "correction": s["correction"]}).json()
            assert rb["draft"]["priority"] == "medium"
        else:
            rb = fresh.client.post("/draft", json={"session_id": sid}).json()
        done = fresh.client.post("/confirm", json={"session_id": sid, "digest": rb["digest"]})
        assert done.json()["action"] == "committed"
        assert done.json()["work_order"]["language"] == s["lang"]


def test_eval_quality_bar_per_language(fresh):
    from app.eval import run_eval

    p = run_eval(fresh.service.retriever).payload
    assert p["total"] >= 80 and p["negatives"] >= 24 and p["hazard_cases"] >= 40
    assert set(p["by_language"]) == {"ta", "hi", "en", "te", "kn", "ml"}
    for lang, row in p["by_language"].items():
        assert row["total"] >= 8, lang
        assert row["hit_at_3"] >= 0.9, (lang, row)
        assert row["refusal_rate"] == 1.0, (lang, row)
        assert row["unsafe_misses"] == 0 and row["false_alarms"] == 0, (lang, row)
