import json
import logging

import httpx
import pytest

from app.adapters.messaging import (
    LogMessenger,
    TelegramMessenger,
    TwilioMessenger,
    WhatsAppMessenger,
    build_messenger,
    is_placeholder,
)
from app.config import Settings
from app.domain.models import Machine, Technician
from app.domain.store import MemoryStore
from app.events import EventBus
from app.tools.notify import escalate_supervisor, notify_technician
from app.tools.work_orders import create_work_order


def settings(**kw):
    return Settings(_env_file=None, **kw)


def mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_whatsapp_template_payload():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    s = settings(messenger="whatsapp", whatsapp_token="tok", whatsapp_phone_number_id="123")
    m = WhatsAppMessenger(s, mock_client(handler))
    r = await m.send("+91 98765 43210", "hi", template="work_order_alert", params=["WO-1", "CNC 3"])
    assert r.ok and r.id == "wamid.1"
    assert seen["url"].endswith("/123/messages") and seen["auth"] == "Bearer tok"
    assert seen["body"]["to"] == "919876543210"
    comp = seen["body"]["template"]["components"][0]["parameters"]
    assert [p["text"] for p in comp] == ["WO-1", "CNC 3"]


async def test_whatsapp_retries_then_fails_gracefully():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    m = WhatsAppMessenger(settings(messenger="whatsapp", whatsapp_token="t",
                                   whatsapp_phone_number_id="1"),
                          mock_client(handler), retry_delay=0)
    r = await m.send("+919876543210", "x")
    assert not r.ok and len(calls) == 2


async def test_placeholder_numbers_never_sent():
    assert is_placeholder("+910000000001") and not is_placeholder("+919876543210")
    m = WhatsAppMessenger(settings(messenger="whatsapp", whatsapp_token="t",
                                   whatsapp_phone_number_id="1"),
                          mock_client(lambda r: pytest.fail("must not call network")))
    r = await m.send("+910000000001", "x")
    assert not r.ok and "not configured" in r.error


async def test_twilio_and_telegram_payloads():
    seen = {}

    def tw(req):
        seen["tw"] = req.content.decode()
        return httpx.Response(201, json={"sid": "SM1"})

    def tg(req):
        seen["tg"] = json.loads(req.content)
        return httpx.Response(200, json={"result": {"message_id": 7}})

    t = TwilioMessenger(settings(messenger="twilio", twilio_account_sid="AC1",
                                 twilio_auth_token="x"), mock_client(tw))
    assert (await t.send("+919876543210", "hello")).id == "SM1"
    assert "whatsapp%3A%2B919876543210" in seen["tw"]
    g = TelegramMessenger(settings(messenger="telegram", telegram_bot_token="b"), mock_client(tg))
    assert (await g.send("555", "hello")).id == "7" and seen["tg"]["chat_id"] == "555"


def test_provider_selection_by_config():
    assert isinstance(build_messenger(settings()), LogMessenger)
    assert build_messenger(settings(messenger="telegram", telegram_bot_token="b")).name == "telegram"


@pytest.fixture
def world():
    s = MemoryStore()
    s.put("machines", "cnc-3", Machine(id="cnc-3", name="CNC 3", type="cnc").to_doc())
    s.put("technicians", "murugan", Technician(
        id="murugan", name="Murugan", whatsapp_number="+919876543210").to_doc())
    return s


async def test_notify_technician_marks_work_order(world):
    cfg, msgr = settings(), LogMessenger()
    wo = create_work_order(world, machine_id="cnc-3", priority="high", assignee="murugan",
                           description="vibration", idempotency_key="n1")
    r = await notify_technician(world, msgr, cfg, technician_id="murugan", wo_id=wo["id"],
                                summary="Spindle vibration")
    assert r["status"] == "sent"
    assert world.get("work_orders", wo["id"])["technician_notified"] is True
    assert wo["id"] in msgr.outbox[0]["text"]


async def test_escalation_ticket_event_and_dedupe(world):
    cfg, msgr, bus = settings(supervisor_contact="+919000000099"), LogMessenger(), EventBus()
    a = await escalate_supervisor(world, msgr, cfg, bus, reason="sparks", machine_id="cnc-3",
                                  severity="critical", session_id="s1", dedupe_key="s1:hazard")
    b = await escalate_supervisor(world, msgr, cfg, bus, reason="sparks", machine_id="cnc-3",
                                  severity="critical", session_id="s1", dedupe_key="s1:hazard")
    assert a["ticket"] == b["ticket"] and b["duplicate"] and a["notified"]
    assert len(msgr.outbox) == 1
    assert bus.replay()[0]["kind"] == "escalation"


async def test_logs_never_contain_full_phone_numbers(world, caplog):
    from app.obs import _JsonFormatter

    msgr = LogMessenger()
    with caplog.at_level(logging.INFO, logger="fixthings.messaging"):
        await msgr.send("+919876543210", "x")
    rec = caplog.records[0]
    assert "9876543210" not in _JsonFormatter().format(rec)
