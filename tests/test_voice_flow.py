"""End-to-end through the real WebSocket, controller, router, gate and stores.

Only the model is scripted (FakeLiveBackend); everything the gateway enforces is real.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from tests.helpers import Call, loud_pcm, make_world

FAULT = "Printer A1 la nozzle block aagudhu, under extrusion, clicking sound"


def drive_to_readback(call: Call) -> dict:
    call.until(lambda e: e["type"] == "caption" and e["role"] == "agent")  # greeting
    call.send_text(FAULT)
    rb = call.until(lambda e: e["type"] == "readback")
    # The operator answers only after hearing the read-back; the gate rejects earlier replies.
    call.until(lambda e: e["type"] == "turn_end")
    return rb


def test_happy_path_one_call_creates_everything_after_spoken_yes(indexed_store):
    app, c, store, messenger, _ = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        rb = drive_to_readback(call)
        assert rb["fields"]["machine"] == "Printer A1" and rb["fields"]["priority"] == "medium"
        sources = call.of("sources")[0]["sources"]
        cites = [s["citation"] for s in sources]
        assert any(x.endswith("ticket") for x in cites)
        assert len(cites) >= 2  # grounded in more than one source

        # NOTHING is written before the operator says yes
        assert store.list("work_orders") == [] and messenger.outbox == []

        call.send_text("aamaam, seri")  # spoken yes (via the model's confirm_read_back)
        call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
        wos = store.list("work_orders")
        assert len(wos) == 1 and wos[0]["status"] == "open" and wos[0]["technician_notified"]
        assert wos[0]["spare_reserved"] and wos[0]["machine_id"] == "printer-a1"
        assert len(messenger.outbox) == 1 and wos[0]["id"] in messenger.outbox[0]["text"]
        reserved = [i for i in store.list("inventory") if i["reserved"]]
        assert len(reserved) == 1
        actions = [(e["tool"], e["status"]) for e in call.of("action")]
        assert ("create_work_order", "created") in actions and ("reserve_spare", "reserved") in actions
        call.send(type="end")
        call.until(lambda e: e["type"] == "call_ended")
    doc = store.get("sessions", call.session["sid"])
    assert doc["outcome"] == "completed" and doc["wo_id"] == wos[0]["id"]
    assert doc["confirmations"][0]["via"] == "voice"
    assert "audio" not in str(doc.keys())  # transcripts only, never raw audio


def test_correction_restarts_readback_before_anything_is_filed(indexed_store):
    app, _, store, messenger, _ = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        first = drive_to_readback(call)
        call.send_text("illa, high priority")
        second = call.until(lambda e: e["type"] == "readback")
        call.until(lambda e: e["type"] == "turn_end")
        assert second["fields"]["priority"] == "high" and second["digest"] != first["digest"]
        assert store.list("work_orders") == []
        call.send_text("yes")
        call.until(lambda e: e["type"] == "readback_confirmed")
        call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
        assert store.list("work_orders")[0]["priority"] == "high"
        assert len(messenger.outbox) == 1


def test_model_cannot_write_without_confirmation(indexed_store):
    results = {}

    async def eager(ctx):  # a misbehaving model that skips the read-back
        await ctx.user()
        await ctx.tool("resolve_machine", spoken_name="Printer A1")
        d = await ctx.tool("draft_work_order", machine_id="printer-a1", priority="medium",
                           description="x", spare_part_id="noz-04")
        results["create"] = await ctx.tool("create_work_order", machine_id="printer-a1",
                                           priority="medium", assignee_id=d["assignee_id"])
        results["notify"] = await ctx.tool("notify_technician", technician_id="arjun",
                                           wo_id="WO-1000")
        results["fake_confirm"] = await ctx.tool("confirm_read_back", draft_digest=d["draft_digest"],
                                                 operator_words="yes")  # read-back never spoken
        results["create2"] = await ctx.tool("create_work_order", machine_id="printer-a1",
                                            priority="medium", assignee_id="arjun")
        await ctx.say("done")

    app, _, store, messenger, _ = make_world(indexed_store, script=eager)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "caption" and e["role"] == "agent")
    assert results["create"]["error"] == "read_back_required"
    assert results["notify"]["error"] == "read_back_required"
    assert results["fake_confirm"]["error"] in ("readback_not_spoken", "no_operator_reply")
    assert results["create2"]["error"] == "read_back_required"
    assert store.list("work_orders") == [] and messenger.outbox == []


def test_hazard_escalates_immediately_even_mid_readback(indexed_store):
    app, c, store, messenger, live = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        drive_to_readback(call)
        call.send_text("spark varudhu, smoke varudhu")
        hz = call.until(lambda e: e["type"] == "hazard")
        assert {"spark", "smoke"} <= set(hz["hazards"])
        esc = call.until(lambda e: e["type"] == "escalation_status")
        assert esc["notified"] and esc["ticket"].startswith("ESC-")
        call.until(lambda e: e["type"] == "caption" and "stop" in e.get("text", "").lower())
        assert any("[SYSTEM ALERT]" in t for t in live.sessions[0].received_texts)
        # a yes after the hazard must not file anything
        call.send_text("yes")
        call.until(lambda e: e["type"] == "turn_end")
        assert store.list("work_orders") == []
    assert len([m for m in messenger.outbox if "ESCALATION" in m["text"]]) == 1  # no double page
    assert len(store.list("escalations")) == 1


def test_no_repair_steps_while_hazard_active(indexed_store):
    out = {}

    async def script(ctx):
        await ctx.user()
        await ctx.tool("resolve_machine", spoken_name="Deep Fryer")
        await ctx.hear("pugai varudhu, hot oil")
        await ctx.user()  # the gateway's [SYSTEM ALERT]
        out["r"] = await ctx.tool("retrieve_knowledge", symptom_text="oil overheating")
        await ctx.say("stop the machine")

    app, *_ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "caption" and "stop" in e.get("text", ""))
    assert out["r"]["status"] == "hazard_active" and "results" not in out["r"]


def test_long_downtime_escalates(indexed_store):
    async def script(ctx):
        await ctx.user()
        await ctx.tool("draft_work_order", machine_id="printer-a1", priority="high",
                       description="mainboard replacement", est_downtime_minutes=600)
        await ctx.say("long downtime")

    app, _, store, messenger, _ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "escalation_status")
        call.until(lambda e: e["type"] == "turn_end")
    assert "Estimated downtime 600" in messenger.outbox[0]["text"]


def test_ambiguous_machine_asks_instead_of_guessing(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "caption" and e["role"] == "agent")
        call.send_text("printer la problem")  # no number; close to several printers
        call.until(lambda e: e["type"] == "turn_end")
        assert not call.of("readback")


def test_unknown_fault_gets_no_verified_fix_and_no_work_order(indexed_store):
    out = {}

    async def script(ctx):
        await ctx.user()
        out["r"] = await ctx.tool("retrieve_knowledge",
                                  symptom_text="wifi bluetooth password login screen")
        await ctx.say("Verified fix kidaikkala. Supervisor ku sollattuma?"
                      if out["r"].get("status") != "ok" else "found a fix")

    app, _, store, *_ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "caption" and "kidaikkala" in e.get("text", ""))
    assert out["r"]["status"] == "no_verified_fix"
    assert store.list("work_orders") == []


def test_barge_in_event_reaches_client(indexed_store):
    async def script(ctx):
        await ctx.user()
        await ctx.say("long sentence...")
        await ctx.interrupted()
        await ctx.say("ok go on")

    app, *_ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "interrupted")
        call.until(lambda e: e["type"] == "caption" and "go on" in e["text"])


def test_time_to_first_audio_is_measured(indexed_store):
    async def script(ctx):
        await ctx.user()
        await ctx.say("hello")
        await ctx.user()
        await ctx.say("reply")

    app, *_ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "turn_end")
        call.ws.send_bytes(loud_pcm())
        time.sleep(0.15)
        call.send_text("hi")
        lat = call.until(lambda e: e["type"] == "latency")
        assert 100 <= lat["ttfa_ms"] < 2000
        assert call.audio_frames >= 1  # model audio is forwarded as binary frames


def test_two_unintelligible_turns_offer_supervisor_handoff(indexed_store):
    async def script(ctx):
        await ctx.user()
        r1 = await ctx.tool("report_unintelligible")
        r2 = await ctx.tool("report_unintelligible")
        assert not r1["handoff"] and r2["handoff"]
        await ctx.say("connecting supervisor")

    app, *_ = make_world(indexed_store, script=script)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "handoff")


def test_close_out_creates_pending_note(indexed_store):
    app, _, store, *_ = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        drive_to_readback(call)
        call.send_text("yes")
        call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
        wo_id = store.list("work_orders")[0]["id"]
        call.send_text(f"close {wo_id} nozzle maathi cold pull pannom")
        call.until(lambda e: e["type"] == "approval_pending")
    notes = store.list("pending_notes")
    assert len(notes) == 1 and notes[0]["status"] == "pending"
    assert store.get("work_orders", wo_id)["status"] == "pending_review"


def test_dropped_connection_resumes_with_state_intact(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        with Call(client) as call:
            rb = drive_to_readback(call)
            sid = call.session["sid"]
        # socket dropped here; the call stays resumable for a grace period
        assert c.calls[sid].detached_at is not None
        with Call(client, resume=sid) as again:
            assert again.session["sid"] == sid and again.session["resumed"]
            assert c.calls[sid].state.draft.digest == rb["digest"]


def test_session_cap_ends_the_call(indexed_store):
    app, _, store, *_ = make_world(indexed_store, max_session_seconds=1)
    with TestClient(app) as client, Call(client) as call:
        err = call.until(lambda e: e["type"] == "error")
        assert err["code"] == "session_cap"
        call.until(lambda e: e["type"] == "call_ended")


def test_live_outage_degrades_gracefully(indexed_store):
    class Broken:
        def connect(self, *a, **k):
            raise ConnectionError("down")

    app, c, *_ = make_world(indexed_store)
    c.live = Broken()
    import app.voice.call as callmod

    callmod.MAX_RECONNECTS = 1
    try:
        with TestClient(app) as client, Call(client) as call:
            err = call.until(lambda e: e["type"] == "error", max_messages=50)
            assert err["code"] == "live_unavailable"
    finally:
        callmod.MAX_RECONNECTS = 3


def test_notification_failure_is_reported_honestly(indexed_store):
    from app.adapters.messaging import SendResult

    class Failing:
        name = "failing"

        async def send(self, *a, **k):
            return SendResult(False, error="HTTP 503")

    app, c, store, *_ = make_world(indexed_store)
    c.messenger = Failing()
    with TestClient(app) as client, Call(client) as call:
        drive_to_readback(call)
        call.send_text("yes")
        call.until(lambda e: e["type"] == "caption" and "message anuppa mudiyala" in e["text"])
        call.send(type="end")
        call.until(lambda e: e["type"] == "call_ended")
    wo = store.list("work_orders")[0]
    assert wo["technician_notified"] is False
    assert store.get("sessions", call.session["sid"])["outcome"] == "completed_partial"


def test_out_of_stock_still_files_order_and_says_so(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    for item in store.list("inventory"):  # empty the shelf
        store.update("inventory", item["id"], lambda d: {**d, "qty": 0})
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "caption" and e["role"] == "agent")
        call.send_text(FAULT)
        rb = call.until(lambda e: e["type"] == "readback")
        call.until(lambda e: e["type"] == "turn_end")
        assert rb["fields"]["spare"] == ""  # demo agent only drafts a spare that is in stock
        call.send_text("yes")
        call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
    assert len(store.list("work_orders")) == 1


def test_button_confirmation_works_and_is_audited(indexed_store):
    app, c, store, *_ = make_world(indexed_store)
    with TestClient(app) as client, Call(client) as call:
        drive_to_readback(call)
        call.send(type="confirm")
        call.until(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""))
        sid = call.session["sid"]
    assert len(store.list("work_orders")) == 1
    assert store.get("sessions", sid)["confirmations"][0]["via"] == "button"


@pytest.mark.parametrize("path", ["/api/calls", "/api/metrics", "/api/approvals", "/api/admin/machines",
                                  "/api/events", "/api/work-orders"])
def test_console_endpoints_require_login(indexed_store, path):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
