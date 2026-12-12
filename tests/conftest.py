"""Shared fixtures: an isolated DB and a freshly imported app per test.

Real keys are never used: dotenv is disabled and keys are blanked before the
app is imported.
"""
import faulthandler
import importlib
import os
import sys
import tempfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

HANG_GUARD_S = int(os.environ.get("TEST_HANG_GUARD_S", "60"))


@pytest.fixture(autouse=True)
def _hang_guard(request):
    """A hung WebSocket test dumps every stack and exits instead of blocking CI."""
    sys.stderr.write("")
    faulthandler.dump_traceback_later(HANG_GUARD_S, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()


def _fresh_app():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["SHOPFLOOR_DB"] = tmp.name
    os.environ["SHOPFLOOR_DISABLE_EMBED"] = "1"
    os.environ["SHOPFLOOR_DISABLE_DOTENV"] = "1"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["TELEGRAM_BOT_TOKEN"] = ""
    os.environ["LIVE_BACKEND"] = "fake"
    os.environ["APP_ENV"] = "test"
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]
    main = importlib.import_module("app.main")
    return main, tmp.name


@pytest.fixture()
def fresh():
    main, path = _fresh_app()
    with TestClient(main.app) as client:
        yield SimpleNamespace(
            client=client, main=main,
            service=sys.modules["app.service"],
            api_voice=sys.modules["app.api_voice"],
            call=sys.modules["app.voice.call"],
            bus=sys.modules["app.events"].bus,
        )
    try:
        main.conn.close()
    except Exception:
        pass
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except OSError:
            pass
