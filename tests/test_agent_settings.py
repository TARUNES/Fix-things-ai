"""Chat and call modes and agent settings are configurable from the console and reach the model."""

from fastapi.testclient import TestClient

from app.genai_client import live_api_version
from app.voice.call import describe_live_error
from tests.conftest import make_settings
from tests.helpers import Call, make_world


def login(client):
    assert client.post("/api/auth/login", json={"passcode": "fixthings"}).status_code == 200


def test_modes_are_public_and_follow_settings(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        assert client.get("/api/modes").json()["chat"] is True
        login(client)
        r = client.put("/api/admin/settings/runtime", json={"chat_enabled": False})
        assert r.status_code == 200
        assert client.get("/api/modes").json() == {"chat": False, "call": True, "plant": "Demo Plant"}
        assert client.post("/api/session", json={}).json()["modes"] == {"chat": False, "call": True}
        # never both off
        assert client.put("/api/admin/settings/runtime",
                          json={"call_enabled": False}).status_code == 422


def test_agent_settings_validated(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        login(client)
        put = lambda d: client.put("/api/admin/settings/runtime", json=d).status_code  # noqa: E731
        assert put({"live_voice": "NotAVoice"}) == 422
        assert put({"vad_start_sensitivity": "medium"}) == 422
        assert put({"vad_silence_ms": 50}) == 422
        assert put({"chat_enabled": "yes"}) == 422
        assert put({"live_voice": "Kore", "vad_start_sensitivity": "low",
                    "greeting": "Vanakkam, FixThings here."}) == 200
        assert "Kore" in client.get("/api/admin/settings/runtime").json()["choices"]["live_voice"]


def test_agent_settings_reach_the_live_session(indexed_store):
    app, c, _, _, live = make_world(indexed_store)
    with TestClient(app) as client:
        login(client)
        client.put("/api/admin/settings/runtime",
                   json={"live_voice": "Kore", "live_language_hint": "ta-IN",
                         "vad_end_sensitivity": "high", "greeting": "Vanakkam, sollunga."})
        with Call(client) as call:
            call.until(lambda e: e["type"] == "turn_end")
    session = live.sessions[0]
    assert session.options["live_voice"] == "Kore"
    assert session.options["live_language_hint"] == "ta-IN"
    assert session.options["vad_end_sensitivity"] == "high"
    assert "Vanakkam, sollunga." in session.received_texts[0]


def test_text_is_ignored_when_chat_is_off(indexed_store):
    app, _, store, _, live = make_world(indexed_store, chat_enabled=False)
    with TestClient(app) as client, Call(client) as call:
        call.until(lambda e: e["type"] == "turn_end")
        call.send_text("CNC 3 spindle vibration")
        call.send(type="end")
        call.until(lambda e: e["type"] == "call_ended")
    assert "CNC 3 spindle vibration" not in live.sessions[0].received_texts


def test_live_uses_v1beta_on_the_gemini_api():
    assert live_api_version(make_settings(gemini_api_key="k")) == "v1beta"
    assert live_api_version(make_settings(gemini_api_key="k", gemini_vertex=True)) is None
    assert live_api_version(make_settings(gemini_api_key="k", live_api_version="v1alpha")) == "v1alpha"


def test_live_errors_are_readable():
    class Response:
        status_code = 404
        body = b"model not found"

    class InvalidStatus(Exception):
        response = Response()

    text = describe_live_error(InvalidStatus("server rejected WebSocket connection: HTTP 404"))
    assert "HTTP 404" in text and "model not found" in text
