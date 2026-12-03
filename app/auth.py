"""Stateless signed tokens (HMAC-SHA256) for pairing, WebSocket access and supervisor login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(secret: str, payload: dict, ttl_seconds: int) -> str:
    body = {**payload, "exp": int(time.time()) + ttl_seconds}
    raw = _b64(json.dumps(body, separators=(",", ":")).encode())
    mac = _b64(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    return f"{raw}.{mac}"


def verify(secret: str, token: str | None, kind: str) -> dict | None:
    """Return the payload if the signature is valid, unexpired and of the expected kind."""
    if not token or "." not in token:
        return None
    raw, _, mac = token.partition(".")
    expected = _b64(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(mac, expected):
        return None
    try:
        payload = json.loads(_unb64(raw))
    except (ValueError, json.JSONDecodeError):
        return None
    if payload.get("exp", 0) < time.time() or payload.get("t") != kind:
        return None
    return payload


class LoginThrottle:
    """Tiny in-memory brute-force guard for the supervisor passcode."""

    def __init__(self, max_failures: int = 5, window_s: int = 300) -> None:
        self._fails: dict[str, list[float]] = {}
        self._max, self._window = max_failures, window_s

    def blocked(self, key: str) -> bool:
        now = time.time()
        recent = [t for t in self._fails.get(key, []) if now - t < self._window]
        self._fails[key] = recent
        return len(recent) >= self._max

    def fail(self, key: str) -> None:
        self._fails.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)
