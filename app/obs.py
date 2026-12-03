"""Structured logging for Cloud Logging, with PII masking."""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from typing import Any

_PHONE_RE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d(?![\w])")


def mask_phone(value: str | None) -> str:
    """'+919876543210' -> '+91*****3210'. Never log the full number."""
    if not value:
        return ""
    digits = re.sub(r"\D", "", value)
    if len(digits) <= 4:
        return "***"
    prefix = "+" if value.strip().startswith("+") else ""
    return f"{prefix}{digits[:2]}{'*' * (len(digits) - 6)}{digits[-4:]}"


def scrub(text: str) -> str:
    return _PHONE_RE.sub(lambda m: mask_phone(m.group(0)), text)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "severity": record.levelname,
            "message": scrub(record.getMessage()),
            "logger": record.name,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
        }
        extra = getattr(record, "fields", None)
        if extra:
            payload.update(
                {k: scrub(v) if isinstance(v, str) else v for k, v in extra.items()}
            )
        if record.exc_info:
            payload["exception"] = scrub(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("google").setLevel(logging.WARNING)


_log = logging.getLogger("fixthings")


def log_event(event: str, **fields: Any) -> None:
    """Emit one structured event (also usable as a log-based metric source)."""
    _log.info(event, extra={"fields": {"event": event, **fields}})
