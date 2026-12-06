import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.obs import mask_phone, scrub


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_local_defaults_load():
    s = make()
    assert s.app_env == "local"
    assert s.live_model == ""  # resolved per endpoint


def test_api_key_is_enough_for_gemini_and_picks_endpoint_model():
    from app.genai_client import endpoint, live_model

    s = make(live_backend="genai", embed_backend="genai", gemini_api_key="k")
    assert endpoint(s) == "studio"
    assert live_model(s) == "gemini-2.5-flash-native-audio-preview-12-2025"
    v = make(live_backend="genai", gemini_api_key="k", gemini_vertex=True)
    assert endpoint(v) == "vertex" and live_model(v) == "gemini-live-2.5-flash-native-audio"
    assert make(gemini_api_key="secret-key").public_view()["gemini_api_key"] == "***"


def test_prod_requires_real_secrets():
    with pytest.raises(ValidationError) as e:
        make(app_env="prod")
    msg = str(e.value)
    assert "SESSION_SECRET" in msg and "SUPERVISOR_PASSCODE" in msg


def test_prod_accepts_proper_config():
    s = make(
        app_env="prod",
        session_secret="x" * 32,
        supervisor_passcode="a-long-passcode",
        open_operator_access=False,
        open_console=False,
    )
    assert s.is_prod


def test_google_backend_requires_project():
    with pytest.raises(ValidationError):
        make(live_backend="genai")


def test_whatsapp_requires_credentials():
    with pytest.raises(ValidationError):
        make(messenger="whatsapp")


def test_blank_env_values_fall_back_to_defaults(tmp_path):
    env = tmp_path / ".env"
    env.write_text("SUPERVISOR_PASSCODE=\nSESSION_SECRET=\nOPEN_OPERATOR_ACCESS=true   # comment\n")
    s = Settings(_env_file=str(env))
    assert s.supervisor_passcode == "fixthings"
    assert s.session_secret == "dev-only-secret-change-me"
    assert s.open_operator_access is True


def test_public_view_redacts_secrets():
    s = make(session_secret="super-secret-value-123456789")
    assert s.public_view()["session_secret"] == "***"


def test_healthz():
    client = TestClient(create_app(make()))
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_phone_masking():
    assert mask_phone("+919876543210") == "+91******3210"
    assert "9876543210" not in scrub("call +91 98765 43210 now")
