"""Live call flow over a real WebSocket with the scripted Live backend.

The model is scripted; the controller, router, gate, service and SQLite are real.
"""
import dataclasses
import json

import pytest
from starlette.websockets import WebSocketDisconnect


def _session(client, language="ta", machine_id=None):
    body = {"language": language}
    if machine_id:
        body["machine_id"] = machine_id
    r = client.post("/api/session", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _recv(ws, until, limit=400):
    """Collect JSON events until one of type `until` (str or set) arrives."""
    targets = {until} if isinstance(until, str) else set(until)
    seen = []
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("type") == "websocket.close":
            raise WebSocketDisconnect(msg.get("code", 1000))
        if msg.get("text") is None:
            continue  # binary audio
        ev = json.loads(msg["text"])
        seen.append(ev)
        if ev["type"] in targets:
            return ev, seen
    raise AssertionError(f"never saw {targets}; got {[e['type'] for e in seen]}")


def _greeted(ws):
    _recv(ws, "ready")
    _recv(ws, "turn_end")  # greeting


def _say(ws, text):
    ws.send_text(json.dumps({"type": "text", "text": text}))


def _spoken(ws):
    """Wait until the read-back turn has finished (spoken + turn_end)."""
    _recv(ws, "readback_spoken")
    _recv(ws, "turn_end")


def test_session_token_and_modes(fresh):
    s = _session(fresh.client, "hi")
    assert s["voice"] == "scripted" and s["language"] == "hi"
    assert fresh.api_voice.verify_token(s["token"])["sid"] == s["sid"]
    assert fresh.api_voice.verify_token(s["token"] + "x") is None
    modes = fresh.client.get("/api/modes").json()
    assert modes["chat"] and modes["call"]
    langs = fresh.client.get("/api/languages").json()
    assert {lang["code"] for lang in langs} == {"ta", "hi", "en", "te", "kn", "ml"}


def test_tanglish_happy_path_files_reserves_and_notifies(fresh):
    s = _session(fresh.client, "ta")
    stock_before = next(p for p in fresh.client.get("/inventory").json()
                        if p["sku"] == "BRG-6205")["stock"]
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "Anna, CNC 3 la spindle la vibration sound varudhu, coolant um leak aagudhu")
        sources, _ = _recv(ws, "sources")
        assert sources["status"] == "ok"
        assert any("12 March ticket" in x["citation"] for x in sources["sources"])
        # The maker manual page and previous fixes follow the verified sources.
        manual, _ = _recv(ws, "manual")
        assert manual["manual"]["model"] == "Haas VF-2"
        assert manual["manual"]["guide"]["doc"] == "haas_mill"
        assert any(f["machine_id"] == "CNC-3" for f in manual["manual"]["past_fixes"])
        readback, _ = _recv(ws, "readback")
        assert readback["fields"]["machine"] == "CNC-3"
        _spoken(ws)
        # Nothing is filed before the operator answers.
        assert fresh.client.get("/workorders").json() == []
        _say(ws, "aamaam")
        _ev, seen = _recv(ws, "turn_end")
        actions = [e for e in seen if e["type"] == "action"]
        assert {a["tool"] for a in actions} >= {"work_order", "reservation", "notification"}
        assert any(e["type"] == "readback_confirmed" and e["via"] == "voice" for e in seen)
    wos = fresh.client.get("/workorders").json()
    assert len(wos) == 1 and wos[0]["machine_id"] == "CNC-3" and wos[0]["language"] == "ta"
    stock_after = next(p for p in fresh.client.get("/inventory").json()
                       if p["sku"] == "BRG-6205")["stock"]
    assert stock_after == stock_before - 1
    assert any(m["recipient_name"] == "Murugan" for m in fresh.client.get("/whatsapp").json())
    summary = fresh.client.get(f"/api/calls/{s['sid']}/summary").json()
    assert summary["sources"] and summary["actions"] and summary["work_orders"]
    assert any(t["role"] == "user" for t in summary["transcript"])
    md = fresh.client.get(f"/api/calls/{s['sid']}/summary?format=md")
    assert md.status_code == 200 and "## Sources" in md.text


def test_correction_issues_new_readback_and_old_digest_is_stale(fresh):
    s = _session(fresh.client, "ta")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 spindle vibration coolant leak")
        first, _ = _recv(ws, "readback")
        _spoken(ws)
        _say(ws, "Illa, medium priority")
        second, _ = _recv(ws, "readback")
        assert second["fields"]["priority"] == "medium"
        assert second["digest"] != first["digest"] and second["version"] == first["version"] + 1
        _spoken(ws)
    # The old digest can never be used to file the work order.
    stale = fresh.client.post("/confirm", json={"session_id": s["sid"],
                                                "digest": first["digest"]})
    assert stale.status_code == 409
    assert stale.json()["detail"]["error"] == "stale_confirmation"


class RogueBrain:
    """A misbehaving model: confirms without waiting for the operator."""

    def __init__(self, mode):
        self.mode = mode

    async def on_text(self, s, text):
        if text.startswith("[SYSTEM]"):
            s.say("Vanakkam")
            return
        if not text.startswith("["):
            s.tool("diagnose", {"symptom_text": text})

    async def on_tool_response(self, s, name, res):
        if name == "diagnose":
            s.tool("read_back_work_order")
        elif name == "read_back_work_order":
            if self.mode == "same_turn":
                # confirm before the read-back turn has even finished
                s.tool("confirm_and_commit", {"draft_digest": res["draft_digest"],
                                              "operator_words": "aamaam"})
            else:
                s.say(res["readback_text"])  # read-back spoken, turn complete
                s.tool("confirm_and_commit", {"draft_digest": res["draft_digest"],
                                              "operator_words": "aamaam"})
        elif name == "confirm_and_commit":
            s.say(res.get("instruction", ""))


@pytest.mark.parametrize("mode,code", [("same_turn", "readback_not_spoken"),
                                       ("no_reply", "no_operator_reply")])
def test_model_cannot_confirm_without_voice_evidence(fresh, mode, code):
    from app.voice.fake_live import FakeLiveBackend

    fresh.api_voice.backend_factory = lambda lang: FakeLiveBackend(lambda: RogueBrain(mode))
    s = _session(fresh.client)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 spindle vibration coolant leak")
        _ev, seen = _recv(ws, {"turn_end"}, limit=400)
        while not any(e["type"] == "action" and e.get("status") == "rejected" for e in seen):
            _ev, more = _recv(ws, {"action", "turn_end"})
            seen += more
        rejected = [e for e in seen if e["type"] == "action" and e["status"] == "rejected"]
        assert rejected[0]["detail"] == code
    assert fresh.client.get("/workorders").json() == []


def test_hazard_mid_call_latches_and_blocks_every_write(fresh):
    s = _session(fresh.client, "ta")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 spindle vibration coolant leak")
        _spoken(ws)
        _say(ws, "wait, panel la smoke varudhu")
        hazard, _ = _recv(ws, "hazard")
        assert "smoke" in hazard["hazards"] and hazard["escalation"]
        _recv(ws, "turn_end")
        _say(ws, "aamaam")  # a voice yes after a hazard
        _ev, seen = _recv(ws, "turn_end")
        assert any(e["type"] == "action" and e.get("detail") == "hazard_active" for e in seen)
        ws.send_text(json.dumps({"type": "confirm"}))  # and the Yes button
        notice, _ = _recv(ws, "notice")
        assert notice["code"] == "hazard_active"
    assert fresh.client.get("/workorders").json() == []
    esc = fresh.client.get("/escalations").json()
    assert len(esc) == 1 and esc[0]["session_id"] == s["sid"]


def test_first_sentence_hazard_latches_session(fresh):
    s = _session(fresh.client, "hi")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 6 panel se dhuaan nikal raha hai")
        hazard, _ = _recv(ws, "hazard")
        assert "smoke" in hazard["hazards"]
    gate = fresh.service.gate_state(s["sid"])
    assert gate and gate["hazard_active"]
    again = fresh.client.post("/diagnose", json={"transcript": "CNC 3 spindle vibration",
                                                 "session_id": s["sid"]})
    assert again.status_code == 409 and again.json()["detail"]["error"] == "hazard_active"


@pytest.mark.parametrize("lang,fault,yes,machine", [
    ("hi", "Bhaiya, pump 1 ke shaft se coolant leak ho raha hai", "haan, theek hai", "PUMP-1"),
    ("te", "Anna, loom 1 lo shuttle jam ayindi, thread break avuthundi", "avunu, sare", "LOOM-1"),
])
def test_hindi_and_telugu_calls_reach_a_filed_work_order(fresh, lang, fault, yes, machine):
    s = _session(fresh.client, lang)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, fault)
        readback, _ = _recv(ws, "readback")
        assert readback["fields"]["machine"] == machine
        _spoken(ws)
        _say(ws, yes)
        _ev, seen = _recv(ws, "turn_end")
        assert any(e["type"] == "readback_confirmed" for e in seen)
    wos = fresh.client.get("/workorders").json()
    assert len(wos) == 1 and wos[0]["machine_id"] == machine and wos[0]["language"] == lang


def test_button_yes_commits_after_spoken_readback(fresh):
    s = _session(fresh.client, "en")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 spindle vibration and coolant leak")
        _spoken(ws)
        ws.send_text(json.dumps({"type": "confirm"}))
        confirmed, _ = _recv(ws, "readback_confirmed")
        assert confirmed["via"] == "button"
    assert len(fresh.client.get("/workorders").json()) == 1


def test_no_verified_fix_and_ambiguous_machine(fresh):
    s = _session(fresh.client, "ta")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 office lunch menu enna")
        src, _ = _recv(ws, "sources")
        assert src["status"] == "no_verified_fix"
        _recv(ws, "turn_end")
        _say(ws, "CNC la vibration sound varudhu")
        cap, seen = _recv(ws, "turn_end")
        agent = " ".join(e["text"] for e in seen if e["type"] == "caption" and e["role"] == "agent")
        assert " ah?" in agent  # asks "CNC-8 ah, CNC-1 ah?" instead of guessing
    gaps = fresh.client.get("/knowledge/gaps").json()
    assert any("lunch" in g["query"] for g in gaps)


def test_close_out_by_voice_creates_pending_note(fresh):
    s = _session(fresh.client, "ta")
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        _say(ws, "CNC 3 spindle vibration coolant leak")
        _spoken(ws)
        _say(ws, "aamaam")
        _recv(ws, "turn_end")
        wo = fresh.client.get("/workorders").json()[0]
        _say(ws, f"close WO {wo['id']} bearing maathinaen, vibration poiduchu")
        pending, _ = _recv(ws, "approval_pending")
        assert pending["wo_id"] == wo["id"]
    wo = fresh.client.get("/workorders").json()[0]
    assert wo["status"] == "resolved" and wo["resolved_at"]
    notes = fresh.client.get("/knowledge").json()
    assert notes[0]["work_order_id"] == wo["id"] and notes[0]["approved"] == 0


# ---------------------------------------------------------------------------
# Transport robustness
# ---------------------------------------------------------------------------
def test_bad_token_and_wrong_origin_are_rejected(fresh):
    with pytest.raises(WebSocketDisconnect) as exc:
        with fresh.client.websocket_connect("/ws/call?token=bogus") as ws:
            ws.receive()
    assert exc.value.code == 4401
    s = _session(fresh.client)
    with pytest.raises(WebSocketDisconnect) as exc:
        with fresh.client.websocket_connect(f"/ws/call?token={s['token']}",
                                            headers={"origin": "https://evil.example"}) as ws:
            ws.receive()
    assert exc.value.code == 4401


def test_oversized_audio_frame_closes_the_call(fresh):
    s = _session(fresh.client)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        ws.send_bytes(b"\x00" * (70 * 1024))
        with pytest.raises(WebSocketDisconnect):
            for _ in range(200):
                msg = ws.receive()
                if msg.get("type") == "websocket.close":
                    raise WebSocketDisconnect(msg.get("code", 1000))


def test_concurrency_cap(fresh):
    fresh.api_voice.settings = dataclasses.replace(fresh.api_voice.settings,
                                                   max_concurrent_calls=0)
    s = _session(fresh.client)
    with pytest.raises(WebSocketDisconnect) as exc:
        with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
            ws.receive()
    assert exc.value.code == 1013


def test_live_failure_reports_live_unavailable(fresh):
    from app.voice.fake_live import FakeLiveBackend

    fresh.api_voice.backend_factory = lambda lang: FakeLiveBackend(fail_times=99)
    s = _session(fresh.client)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        err, seen = _recv(ws, "error")
        assert err["code"] == "live_unavailable"
        assert any(e["type"] == "reconnecting" for e in seen)
        _recv(ws, "call_ended")


def test_session_cap_ends_call(fresh):
    fresh.call.settings = dataclasses.replace(fresh.call.settings, max_session_seconds=1)
    s = _session(fresh.client)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        err, _ = _recv(ws, "error")
        assert err["code"] == "session_cap"
        ended, _ = _recv(ws, "call_ended")
        assert ended["reason"] == "session_cap"


def test_live_calls_and_sse_stream_events(fresh):
    s = _session(fresh.client)
    with fresh.client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        _greeted(ws)
        calls = fresh.client.get("/api/live-calls").json()
        assert calls and calls[0]["session_id"] == s["sid"]
    body = fresh.client.get("/api/events?once=1").text
    assert "event: call_started" in body and "event: caption" in body
    last = max(int(line[4:]) for line in body.splitlines() if line.startswith("id: "))
    tail = fresh.client.get("/api/events?once=1", headers={"Last-Event-ID": str(last)}).text
    assert "event: call_started" not in tail
