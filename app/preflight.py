"""Pre-demo readiness checks. No network calls and no secret values."""
from __future__ import annotations

import os
import sqlite3
from urllib.parse import urlsplit

from . import db, manuals
from .settings import settings

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def is_demo(conn: sqlite3.Connection) -> bool:
    try:
        return db.get_meta(conn, "demo_data") == "1"
    except sqlite3.Error:
        return False


def _check(cid: str, label: str, ok: bool, detail: str, fallback: str) -> dict:
    return {"id": cid, "label": label, "ok": bool(ok), "detail": detail, "fallback": fallback}


def _db_check(conn: sqlite3.Connection) -> dict:
    try:
        conn.execute("SELECT 1").fetchone()
        path = db._db_file(conn)
        if path is None:
            return _check("db", "Database", True, "in-memory database", "")
        writable = os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)
        detail = f"{path.name} is {'writable' if writable else 'read-only'}"
        return _check("db", "Database", writable, detail,
                      "Point SHOPFLOOR_DB at a writable file")
    except Exception as exc:
        return _check("db", "Database", False, type(exc).__name__,
                      "Point SHOPFLOOR_DB at a writable file")


def _https_check(request, base: str) -> dict:
    url = base or (str(request.base_url).rstrip("/") if request is not None else "")
    parts = urlsplit(url) if url else None
    host = parts.hostname if parts else None
    if parts and parts.scheme == "https":
        return _check("https", "Public HTTPS URL", True, f"phones can open {parts.netloc}",
                      "")
    if host in LOCAL_HOSTS:
        return _check("https", "Public HTTPS URL", True,
                      "localhost is fine on this laptop; phone microphones need HTTPS "
                      "(set PUBLIC_BASE_URL to an https tunnel)",
                      "Demo from the laptop browser")
    return _check("https", "Public HTTPS URL", False,
                  "phone microphones need HTTPS; set PUBLIC_BASE_URL",
                  "Demo from the laptop browser")


def _manuals_check() -> dict:
    try:
        c = manuals.catalog()
        ok = c["downloaded"] == c["total"]
        return _check("manuals", "Maker manuals", ok, f"{c['downloaded']}/{c['total']} PDFs verified",
                      "Steps and page numbers only, no page images; run .\\tasks.ps1 manuals")
    except Exception as exc:  # noqa: BLE001
        return _check("manuals", "Maker manuals", False, type(exc).__name__,
                      "Steps and page numbers only; run .\\tasks.ps1 manuals")


def run_preflight(conn: sqlite3.Connection, retriever, *, request=None) -> dict:
    from .api_voice import voice_mode  # noqa: PLC0415 - avoid import cycle at load

    docs = len(getattr(retriever, "docs", []) or [])
    checks = [
        _db_check(conn),
        _check("retrieval", "Verified-fix index", docs > 0, f"{docs} documents indexed",
               "Re-seed the database or ingest documents"),
        _check("gemini", "Gemini", settings.gemini_enabled,
               "configured" if settings.gemini_enabled else "no API key set",
               "Deterministic retrieval and rules; answers still cite sources"),
        _check("live", "Live voice", settings.live_enabled,
               f"backend={settings.live_backend} mode={voice_mode()} "
               f"model={settings.live_models()[0] if settings.live_enabled else 'n/a'}",
               "Scripted voice and browser speech"),
        _manuals_check(),
        _https_check(request, settings.public_base_url.strip().rstrip("/")),
        _check("eval", "Eval run saved", db.get_meta(conn, "eval_last") is not None,
               "eval_last present" if db.get_meta(conn, "eval_last") is not None
               else "run POST /eval/run before judging",
               "Run the eval from the console"),
    ]
    by_id = {c["id"]: c for c in checks}
    return {
        "ready": by_id["db"]["ok"] and by_id["retrieval"]["ok"],
        "checks": checks,
        "public_base_url": settings.public_base_url,
        "demo": is_demo(conn),
    }
