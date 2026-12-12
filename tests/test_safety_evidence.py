"""Evidence endpoints: gate blocks, voice share, new KPIs, preflight, QR base, off-script."""
import dataclasses
import io
import sys

import segno


def _metrics():
    return sys.modules["app.metrics"]


def _diagnose(client, text="CNC 3 spindle vibration coolant leak"):
    return client.post("/diagnose", json={"transcript": text, "confidence": 0.95}).json()


def test_gate_block_and_voice_share_over_http(fresh):
    c = fresh.client
    d = _diagnose(c)
    rb = c.post("/draft", json={"session_id": d["session_id"]}).json()
    r = c.post("/confirm", json={"session_id": d["session_id"], "digest": rb["digest"],
                                 "via": "voice", "operator_words": "illa, medium priority"})
    assert r.status_code == 409
    safety = c.get("/api/safety").json()
    assert safety["blocks_total"] == 1
    assert safety["blocks_by_reason"] == {"operator_did_not_agree": 1}
    block = safety["latest_blocks"][0]
    assert block["code"] == "operator_did_not_agree"
    assert "illa" in block["transcript"]

    ok = c.post("/confirm", json={"session_id": d["session_id"], "digest": rb["digest"],
                                  "via": "voice", "operator_words": "aamaam"})
    assert ok.json()["action"] == "committed"
    k = _metrics().kpis(fresh.service.conn)
    assert k["voice_share"] == 1.0
    assert (k["voice_confirmed_sessions"], k["confirmed_sessions"]) == (1, 1)
    row = fresh.service.conn.execute(
        "SELECT confirmed_via, channel FROM call_events WHERE event='commit'").fetchone()
    assert (row["confirmed_via"], row["channel"]) == ("voice", "http")


def test_button_commit_lowers_voice_share_and_no_commit_gives_none(fresh):
    c = fresh.client
    assert _metrics().kpis(fresh.service.conn)["voice_share"] is None
    d = _diagnose(c)
    rb = c.post("/draft", json={"session_id": d["session_id"]}).json()
    c.post("/confirm", json={"session_id": d["session_id"], "digest": rb["digest"]})
    assert _metrics().kpis(fresh.service.conn)["voice_share"] == 0.0


def test_hazard_active_block_is_logged_with_hazard_flag(fresh):
    c = fresh.client
    d = _diagnose(c)
    sid = d["session_id"]
    rb = c.post("/draft", json={"session_id": sid}).json()
    esc = c.post("/correct", json={"session_id": sid,
                                   "correction": "wait, smoke and sparks from the panel"}).json()
    assert esc["action"] == "escalate"
    r = c.post("/confirm", json={"session_id": sid, "digest": rb["digest"]})
    assert r.json()["detail"]["error"] == "hazard_active"
    s = c.get("/api/safety").json()
    assert s["blocks_by_reason"]["hazard_active"] == 1
    assert s["hazards_stopped"] == 2  # the escalation and the blocked write
    assert fresh.service.conn.execute(
        "SELECT hazard FROM call_events WHERE event='gate_block'").fetchone()["hazard"] == 1


def test_nested_rejection_logs_one_gate_block(fresh):
    fresh.client.post("/knowledge/approve", json={"knowledge_id": 999})
    n = fresh.service.conn.execute(
        "SELECT COUNT(*) c FROM call_events WHERE event='gate_block'").fetchone()["c"]
    assert n == 1
    row = fresh.service.conn.execute(
        "SELECT outcome FROM call_events WHERE event='gate_block'").fetchone()
    assert row["outcome"] == "not_found"


def test_record_event_overrides(fresh):
    conn = fresh.service.conn
    _metrics().record_event(conn, event="diagnose", session_id="s1", created_at="2026-01-02T03:04:05",
                            cost_inr=0.42, confirmed_via="voice", tokens_in=10)
    row = conn.execute("SELECT * FROM call_events WHERE session_id='s1'").fetchone()
    assert (row["created_at"], row["cost_inr"], row["confirmed_via"]) == \
        ("2026-01-02T03:04:05", 0.42, "voice")


def test_new_kpis_on_a_fixed_fixture(fresh):
    from datetime import datetime
    conn = fresh.service.conn
    now = datetime(2026, 12, 12, 12, 0, 0)
    wos = [
        ("2026-12-10T08:00:00", "CNC-3", "spindle vibration, coolant leak", "Murugan",
         "BRG-6205", "resolved", "2026-12-10T10:00:00", "swapped bearing"),
        ("2026-12-11T08:00:00", "CNC-3", "coolant leak", "Murugan", "SEAL-CP12", "open", None, None),
        ("2026-12-12T09:00:00", "PUMP-1", "coolant leak", "Saravanan", "SEAL-CP12", "resolved",
         "2026-12-12T09:30:00", "new seal"),
    ]
    for created, mid, sym, tech, sku, status, res, what in wos:
        conn.execute(
            "INSERT INTO work_orders (created_at, machine_id, symptom, priority, technician, "
            "part_sku, status, resolved_at, what_worked, source) VALUES (?,?,?,?,?,?,?,?,?,'t')",
            (created, mid, sym, "high", tech, sku, status, res, what))
    conn.execute(
        "INSERT INTO knowledge (created_at, machine_id, symptom, what_worked, approved, status) "
        "VALUES ('2026-12-12T10:00:00','CNC-3','x','y',1,'approved')")
    conn.commit()
    m = _metrics()
    s = dataclasses.replace(m.settings, downtime_cost_inr_per_min=2.0)
    m.settings = s
    k = m.kpis(conn, now)
    assert k["n"]["mttr"] == 2 and k["n"]["cited"] == 3
    assert k["mttr_minutes"] == 75.0
    trend = {d["date"]: d for d in k["mttr_trend"]}
    assert len(k["mttr_trend"]) == 14
    assert trend["2026-12-10"] == {"date": "2026-12-10", "mttr_minutes": 120.0, "n": 1}
    assert trend["2026-12-12"]["mttr_minutes"] == 30.0
    assert k["top_faults"][0] == {"symptom": "coolant leak", "count": 3}
    bm = k["by_machine"]
    assert len(bm) == 12 and bm["CNC-1"]["work_orders_30d"] == 0
    assert bm["CNC-3"]["work_orders_30d"] == 2 and bm["CNC-3"]["open_jobs"] == 1
    assert bm["CNC-3"]["repeats"] == 1 and bm["CNC-3"]["mttr_minutes"] == 120.0
    assert bm["CNC-3"]["last_fix"] == "swapped bearing"
    assert bm["CNC-3"]["spark"][-3:] == [1, 1, 0] and len(bm["CNC-3"]["spark"]) == 14
    load = {r["technician"]: r for r in k["technician_load"]}
    assert load["Murugan"] == {"technician": "Murugan", "open": 1, "resolved": 1}
    growth = {d["date"]: d for d in k["knowledge_growth"]}
    assert growth["2026-12-12"] == {"date": "2026-12-12", "captured": 1, "approved": 1}
    assert k["impact"]["cost_per_min"] == 2.0 and k["impact"]["cost_is_assumption"] is True
    assert k["impact"]["cost_inr"] == round(k["downtime_minutes_month"] * 2.0, 2)
    assert "voice_share" in k["definitions"]


def test_eval_last_is_404_then_200(fresh):
    c = fresh.client
    assert c.get("/eval/last").status_code == 404
    ran = c.post("/eval/run").json()
    last = c.get("/eval/last")
    assert last.status_code == 200 and last.json() == ran


def test_preflight_is_ready_and_leaks_no_secret(fresh):
    body = fresh.client.get("/preflight").json()
    assert body["ready"] is True and body["demo"] is False
    assert {c["id"] for c in body["checks"]} >= {"db", "retrieval", "gemini", "live", "https", "eval"}
    assert all("fallback" in c and "detail" in c for c in body["checks"])
    assert fresh.client.get("/api/preflight").json()["ready"] is True

    pre = sys.modules["app.preflight"]
    pre.settings = dataclasses.replace(pre.settings, gemini_api_key="SECRET-KEY-123",
                                       session_secret="SECRET-SESSION-456")
    out = pre.run_preflight(fresh.service.conn, fresh.service.retriever)
    text = str(out)
    assert "SECRET-KEY-123" not in text and "SECRET-SESSION-456" not in text
    assert next(c for c in out["checks"] if c["id"] == "gemini")["ok"] is True


def test_machine_history_404_and_200(fresh):
    c = fresh.client
    assert c.get("/api/machines/NOPE-1/history").status_code == 404
    body = c.get("/api/machines/CNC-3/history").json()
    assert body["machine"]["id"] == "CNC-3"
    kinds = {t["kind"] for t in body["timeline"]}
    assert "ticket" in kinds
    dates = [t["date"] for t in body["timeline"]]
    assert dates == sorted(dates, reverse=True)
    assert body["timeline"][0]["source"].startswith("Ticket ")
    assert set(body["kpis"]) >= {"work_orders_30d", "mttr_minutes", "repeats", "last_fix",
                                 "last_date", "open_jobs", "top_symptoms"}


def test_qr_uses_validated_https_base(fresh):
    c = fresh.client
    base = "https://demo.example.com"
    svg = c.get("/qr/CNC-3.svg", params={"base": base + "/"})
    expected = io.BytesIO()
    segno.make(base + "/m/CNC-3", error="m").save(expected, kind="svg", scale=5, border=2,
                                                   xmldecl=False)
    assert svg.content == expected.getvalue()
    assert c.get("/api/qr", params={"base": base, "machine_id": "CNC-3"}).json() == \
        {"base": base, "url": base + "/m/CNC-3"}
    sheet = c.get("/qr/sheet", params={"base": base}).text
    assert "/qr/CNC-3.svg?base=https%3A%2F%2Fdemo.example.com" in sheet
    for bad in ("ftp://x.example.com", "javascript:alert(1)", "https://u:p@x.example.com",
                "https://x.example.com/?a=b", "not a url"):
        assert c.get("/qr/CNC-3.svg", params={"base": bad}).status_code == 400
        assert c.get("/qr/sheet", params={"base": bad}).status_code == 400
    assert c.get("/qr/CNC-3.svg").status_code == 200


def test_inventory_reorder_and_usage(fresh):
    conn = fresh.service.conn
    conn.execute("INSERT INTO work_orders (created_at, machine_id, symptom, part_sku, status) "
                 "VALUES (datetime('now','localtime'),'CNC-3','x','BELT-V40','open')")
    conn.commit()
    rows = {r["sku"]: r for r in fresh.client.get("/inventory").json()}
    assert rows["PUMP-CL1"]["reorder"] is True       # stock 1
    assert rows["BELT-V40"]["reorder"] is False      # stock 8
    assert rows["BELT-V40"]["used_30d"] == 1 and rows["FUSE-16A"]["used_30d"] == 0
    assert rows["BELT-V40"]["cover_days"] == 240.0 and rows["FUSE-16A"]["cover_days"] is None


def test_inventory_flags_fast_moving_part_before_it_runs_out(fresh):
    # BRG-6205 has 2 on the shelf; 10 used in 30 days is 2 days of cover, under the 7-day lead time.
    conn = fresh.service.conn
    for _ in range(10):
        conn.execute("INSERT INTO work_orders (created_at, machine_id, symptom, part_sku, status) "
                     "VALUES (datetime('now','localtime','-1 day'),'CNC-3','x','BRG-6205','resolved')")
    conn.commit()
    row = {r["sku"]: r for r in fresh.client.get("/inventory").json()}["BRG-6205"]
    assert row["stock"] - row["reserved"] == 2 and row["cover_days"] == 6.0
    assert row["reorder"] is True


def test_offscript_pack_runs_without_writing_work_orders(fresh):
    c = fresh.client
    assert c.get("/eval/offscript/last").status_code == 404
    out = c.post("/eval/offscript").json()
    assert out["total"] >= 40
    assert out["failures"] == [], out["failures"]
    assert out["passed"] == out["total"]
    assert c.get("/workorders").json() == []
    assert c.get("/eval/offscript/last").json()["total"] == out["total"]
    cats = {x["category"] for x in out["cases"]}
    assert {"empty", "gibberish", "hazard_after_readback", "long_input", "no_verified_fix"} <= cats


_COUNT_TABLES = ("work_orders", "escalations", "knowledge_gaps", "call_events",
                 "sessions", "whatsapp_log")


def test_offscript_pack_leaves_no_rows_behind(fresh):
    c = fresh.client
    _diagnose(c)  # a pre-existing session and events that must survive
    conn = fresh.service.conn

    def counts():
        return {t: conn.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
                for t in _COUNT_TABLES}

    before = counts()
    assert before["sessions"] >= 1 and before["call_events"] >= 1
    out = c.post("/eval/offscript").json()
    assert out["failures"] == [] and out["total"] >= 40
    assert counts() == before
    assert conn.execute(
        "SELECT COUNT(*) n FROM sessions WHERE session_id LIKE 'offscript-%'").fetchone()["n"] == 0
