"""Logging, security headers and rate limiting.

* Structured JSON logs on stdout; secrets are redacted before writing.
* A strict Content Security Policy: scripts only from this origin, no inline
  scripts or event-handler attributes.
* A small in-memory sliding-window rate limiter per client and route group.
  (Per process; put a gateway limiter in front for multi-instance deploys.)
"""
from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
from collections import defaultdict, deque

_SECRET_RX = re.compile(
    r"(?i)((?:api[_-]?key|token|secret|passcode|password|authorization)"
    r"[\"']?\s*[:=]\s*[\"']?)([^\s\"'&,]+)"
)
_KEY_SHAPES = re.compile(r"\b(AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-]{20,}|"
                         r"\d{8,10}:[0-9A-Za-z_\-]{30,})\b")


def redact(text: str) -> str:
    text = _SECRET_RX.sub(lambda m: m.group(1) + "***", text)
    return _KEY_SHAPES.sub("***", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(record.created)),
            "level": record.levelname, "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            payload.update({k: redact(str(v)) if isinstance(v, str) else v
                            for k, v in extra.items()})
        if record.exc_info:
            payload["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


_configured = False


def configure_logging(level: str = "INFO") -> None:
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("shopfloor")
    root.handlers[:] = [handler]
    root.setLevel(level.upper() if isinstance(level, str) else "INFO")
    root.propagate = False
    _configured = True


_req_log = logging.getLogger("shopfloor.http")


def log_request(method: str, path: str, status: int, ms: int) -> None:
    if path.startswith("/static") or path in ("/healthz",):
        return
    _req_log.info("request", extra={"fields": {"method": method, "path": path,
                                               "status": status, "ms": ms}})


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' ws: wss:; "
       "worker-src 'self' blob:; font-src 'self'; object-src 'none'; base-uri 'self'; "
       "frame-ancestors 'none'; form-action 'self'")


def security_headers(response) -> None:
    h = response.headers
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = max(1, int(per_minute))
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True
