"""Demo seed: deterministic, plausible, and it leaves the retrieval corpus alone."""
import hashlib
import json
import sqlite3
from datetime import datetime

import pytest

from app import db, demo_seed, metrics

NOW = datetime(2026, 12, 12, 12, 0, 0)
FIXTURE_TABLES = ("machines", "parts", "tickets", "manual_excerpts", "chats", "technicians",
                  "ingested_chunks")


def _digest(conn: sqlite3.Connection, tables) -> str:
    h = hashlib.sha256()
    for t in tables:
        for row in conn.execute(f"SELECT * FROM {t} ORDER BY 1"):
            h.update(repr(tuple(row)).encode())
    return h.hexdigest()


@pytest.fixture()
def seeded(tmp_path):
    path = tmp_path / "demo.db"
    summary = demo_seed.seed_database(path, now=NOW)
    conn = db.connect(path)
    yield summary, conn, path
    conn.close()


def test_summary_matches_the_planned_outcomes(seeded):
    s, conn, _ = seeded
    assert (s["sessions"], s["commits"], s["escalations"], s["refusals"], s["clarifies"]) == \
        (120, 62, 20, 10, 28)
    assert (s["work_orders"], s["resolved"], s["open"]) == (62, 58, 4)
    assert s["gate_blocks"] == 18
    assert 6 <= s["hazard_events"] <= 8
    assert s["knowledge_gaps"] == 7 and s["pending_knowledge"] == 5
    per_session = [r["c"] for r in conn.execute(
        "SELECT COUNT(*) c FROM call_transcripts GROUP BY session_id")]
    assert len(per_session) == 120 and all(3 <= c <= 6 for c in per_session)


def test_kpis_on_seeded_database(seeded):
    _, conn, _ = seeded
    k = metrics.kpis(conn, NOW)
    assert isinstance(k["mttr_minutes"], float)
    assert 0.6 <= k["resolved_at_machine_rate"] <= 0.95
    assert round(k["resolved_at_machine_rate"], 3) == round(62 / 82, 3)
    assert sum(1 for d in k["trend"] if d["sessions"] > 0) >= 10
    assert len(k["language_mix"]) == 6
    assert any(d["n"] for d in k["mttr_trend"])
    assert len(k["by_machine"]) == 12
    assert k["top_faults"] and k["technician_load"]
    assert sum(d["captured"] for d in k["knowledge_growth"]) > 0
    assert 0.7 <= k["voice_share"] <= 0.8
    # last 14 days all active in the raw events, not just the KPI trend
    days = {r[0] for r in conn.execute(
        "SELECT DISTINCT substr(created_at,1,10) FROM call_events WHERE event='call_started'")}
    assert len(days) == 30


def test_escalations_are_acknowledged_and_ack_time_is_plausible(seeded):
    _, conn, _ = seeded
    assert conn.execute(
        "SELECT COUNT(*) FROM escalations WHERE acknowledged_at IS NULL OR status='open'"
    ).fetchone()[0] == 0
    s = metrics.safety(conn)
    assert 1 <= s["median_ack_minutes"] <= 6
    assert set(s["blocks_by_reason"]) == set(demo_seed.GATE_CODES)
    assert s["blocks_total"] == 18 and s["refusals"] == 10


def test_json_columns_are_valid_and_costs_are_in_range(seeded):
    _, conn, _ = seeded
    for row in conn.execute("SELECT sources_json, actions_json, cost_inr, created_at "
                            "FROM call_events"):
        assert isinstance(json.loads(row["sources_json"]), list)
        assert isinstance(json.loads(row["actions_json"]), list)
        if row["cost_inr"] is not None:
            assert 0.15 <= row["cost_inr"] <= 0.65
        assert row["created_at"] <= NOW.isoformat(timespec="seconds")


def test_fixtures_and_retrieval_corpus_are_untouched(seeded, tmp_path):
    _, conn, _ = seeded
    fresh = db.connect(tmp_path / "fresh.db")
    db.init_db(fresh)
    try:
        assert _digest(conn, FIXTURE_TABLES) == _digest(fresh, FIXTURE_TABLES)
        assert conn.execute("SELECT COUNT(*) FROM knowledge WHERE approved=1").fetchone()[0] == 0
    finally:
        fresh.close()


def test_seed_is_deterministic_and_marks_demo(seeded, tmp_path):
    _, conn, _ = seeded
    again = demo_seed.seed_database(tmp_path / "again.db", now=NOW)
    other = db.connect(tmp_path / "again.db")
    try:
        tables = ("call_events", "call_transcripts", "work_orders", "escalations",
                  "knowledge_gaps", "knowledge", "whatsapp_log")
        assert _digest(conn, tables) == _digest(other, tables)
        assert again["events"] == conn.execute("SELECT COUNT(*) FROM call_events").fetchone()[0]
    finally:
        other.close()
    assert db.get_meta(conn, "demo_data") == "1"
    assert db.get_meta(conn, "demo_seed") == str(demo_seed.DEFAULT_SEED)
    assert db.get_meta(conn, "demo_generated_at") == NOW.isoformat(timespec="seconds")


def test_reseeding_in_place_resets_history(seeded):
    _, conn, _ = seeded
    conn.execute("INSERT INTO app_meta (key, value) VALUES ('eval_last', '{}')")
    conn.commit()
    demo_seed.seed(conn, now=NOW)
    assert db.get_meta(conn, "eval_last") is None
    assert conn.execute("SELECT COUNT(*) FROM work_orders").fetchone()[0] == 62


def test_health_reports_demo_flag(fresh):
    assert fresh.client.get("/health").json()["demo"] is False
    demo_seed.seed(fresh.service.conn, now=NOW)
    body = fresh.client.get("/health").json()
    assert body["demo"] is True
    assert "public_base_url" in body
