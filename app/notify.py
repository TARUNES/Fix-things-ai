"""Technician notification.

Default MODE is 'mock': we store the message in whatsapp_log and print it.
Set ENABLE_WHATSAPP=true plus Twilio creds in the environment to send for real.

PRODUCTION would use the WhatsApp Business API / Twilio with delivery receipts,
templated messages and opt-in handling. The real-send block below is a clearly
marked stub so no network call happens during the demo.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime

import httpx

from .settings import settings


def _telegram_chat(to: str, recipient_name: str) -> str | None:
    if recipient_name == "Duty Supervisor" and settings.supervisor_telegram_chat_id:
        return settings.supervisor_telegram_chat_id
    try:
        mapping = json.loads(settings.telegram_chat_ids or "{}")
    except json.JSONDecodeError:
        mapping = {}
    return mapping.get(recipient_name) or mapping.get(to)


def _send_telegram(chat_id: str, body: str) -> tuple[bool, str]:
    """Send a real message when Telegram is configured. Never log the token."""
    if not settings.telegram_bot_token:
        return False, "no_token"
    try:
        response = httpx.post(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": body},
            timeout=10.0,
        )
        response.raise_for_status()
        return True, "sent"
    except Exception as exc:  # network boundary
        return False, f"failed:{type(exc).__name__}"


def send_whatsapp(conn: sqlite3.Connection, to: str, recipient_name: str, body: str,
                  *, commit: bool = True, plant_id: str | None = None) -> dict:
    """Default mode is a local mock. WhatsApp and Telegram are opt-in."""
    whatsapp_enabled = os.environ.get("ENABLE_WHATSAPP", "false").lower() == "true"
    telegram_chat = _telegram_chat(to, recipient_name)
    mode = "mock"
    delivery = "stored_only"

    if whatsapp_enabled:
        # --- REAL INTEGRATION HOOK (not exercised in the demo) -------------
        # from twilio.rest import Client
        # client = Client(os.environ["TWILIO_ACCOUNT_SID"],
        #                 os.environ["TWILIO_AUTH_TOKEN"])
        # client.messages.create(
        #     from_=f"whatsapp:{os.environ['TWILIO_WHATSAPP_FROM']}",
        #     to=f"whatsapp:{to}", body=body)
        # -------------------------------------------------------------------
        mode = "live"
        delivery = "whatsapp_stub"
    elif settings.telegram_bot_token and telegram_chat:
        ok, detail = _send_telegram(telegram_chat, body)
        mode = "telegram" if ok else "telegram_failed"
        delivery = detail

    created = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        'INSERT INTO whatsapp_log (created_at, "to", recipient_name, body, mode, plant_id) '
        "VALUES (?,?,?,?,?,?)",
        (created, to, recipient_name, body, mode, plant_id or settings.plant_id),
    )
    if commit:
        conn.commit()
    print(f"[Notify:{mode}] -> {recipient_name} {to}: {body}")
    return {"id": cur.lastrowid, "to": to, "recipient_name": recipient_name,
            "body": body, "mode": mode, "delivery": delivery,
            "created_at": created}
