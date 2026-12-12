"""When the plant has no past fix, the maker manual answers, cited, and still
nothing off-topic gets an answer. Also covers the symptom-word boundaries and
the machine-family filter found while fixing "Pump 2 noisy ah iruku"."""
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def client(fresh):
    return fresh.client


def _diag(client, text):
    return client.post("/diagnose", json={"transcript": text, "confidence": 0.95}).json()


def test_pump_noise_is_answered_from_the_bucher_manual(fresh):
    r = _diag(fresh.client, "Pump 2 la konjam noicey ah iruku")
    assert r["action"] == "diagnose" and r["source_scope"] == "manual_only"
    src = r["sources"][0]
    assert src["kind"] == "maker_manual" and "M Series Power Unit Manual page 8" in src["source"]
    assert "check oil level" in r["reply"].lower() and "page 8" in r["reply"]
    d = r["suggested_draft"]
    assert d["machine_id"] == "PUMP-2" and d["technician"] == "Saravanan" and d["manual_page"] == 8
    assert r["manual"]["guide"]["id"] == "bucher_trouble"
    # The plant still has no fix of its own, so the gap is logged for the supervisor.
    gaps = fresh.client.get("/knowledge/gaps").json()
    assert any(g["machine_id"] == "PUMP-2" for g in gaps)
    # And the normal gated flow still files the work order.
    sid = r["session_id"]
    rb = fresh.client.post("/draft", json={"session_id": sid}).json()
    done = fresh.client.post("/confirm", json={"session_id": sid, "digest": rb["digest"]}).json()
    assert done["work_order"]["machine_id"] == "PUMP-2"


def test_off_topic_never_gets_a_manual_answer(client):
    negatives = json.loads((DATA / "eval" / "negatives.json").read_text(encoding="utf-8"))
    answered = [n["query"] for n in negatives if _diag(client, n["query"])["action"] == "diagnose"]
    assert answered == []
    # A bare noise on a CNC is not enough to open the spindle guide.
    assert _diag(client, "CNC 3 la canteen fan sathham varudhu")["action"] == "none"


def test_a_cnc_fix_is_never_offered_for_a_pump(client):
    r = _diag(client, "Pump 2 la satham varudhu")
    for s in r.get("sources", []):
        assert "CNC" not in s["source"], s


@pytest.mark.parametrize("machine,text,source", [
    ("CNC-3", "வைப்ரேஷன் வருது, கூலன்ட் லீக்", "Past ticket 2026-03-12 (CNC-3)"),
    ("PUMP-1", "कूलेंट लीक हो रहा है", "Past ticket 2026-05-15 (PUMP-1)"),
    ("LOOM-1", "நூல் அடிக்கடி அறுந்து போகுது", "Past ticket 2026-08-28 (LOOM-1)"),
])
def test_native_script_speech_finds_the_plant_fix(client, machine, text, source):
    # Live speech arrives in Tamil/Devanagari script; tickets are in English.
    r = client.post("/diagnose", json={"transcript": text, "confidence": 0.95,
                                       "machine_id": machine}).json()
    assert r["action"] == "diagnose" and r["sources"][0]["source"] == source


def test_symptom_words_match_whole_words():
    from app.intent import extract
    assert "jam" not in extract("Pump 2 la konjam noise", 1.0).symptoms  # konjam
    assert "fuse" not in extract("CNC 3 office lunch", 1.0).symptoms      # office
    assert "vibration" in extract("CNC 3 vibrating badly", 1.0).symptoms   # stem
    assert "sound" in extract("pump 2 noisy ah iruku", 1.0).symptoms
    assert "fuse" in extract("CNC 6 fuse tripped", 1.0).symptoms


def test_live_call_speaks_the_manual_when_plant_has_no_fix(fresh):
    from tests.test_voice import _greeted, _recv, _say, _session
    s = _session(fresh.client, "ta")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "Pump 2 noisy ah iruku")
        _ev, seen = _recv(ws, "readback")
    kinds = [e["type"] for e in seen]
    src = next(e for e in seen if e["type"] == "sources")
    assert src["status"] == "ok" and "page 8" in src["sources"][0]["citation"]
    assert "manual" in kinds and "readback" in kinds
    said = " ".join(e.get("text", "") for e in seen if e["type"] == "caption")
    assert "page 8" in said and "oil level" in said


def test_live_config_turns_model_thinking_off():
    from types import SimpleNamespace

    from app.voice.genai_live import build_live_config
    cfg = build_live_config(SimpleNamespace(live_thinking_budget=0), "x", [])
    assert cfg.thinking_config.thinking_budget == 0
