"""Messaging providers behind one contract. Swap providers by config, not code."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import Settings
from app.obs import mask_phone

log = logging.getLogger("fixthings.messaging")


@dataclass
class SendResult:
    ok: bool
    id: str = ""
    error: str = ""


class Messenger(Protocol):
    name: str

    async def send(
        self, to: str, text: str, *, template: str | None = None, params: list[str] | None = None
    ) -> SendResult: ...


def is_placeholder(address: str) -> bool:
    """Seed data uses +91000000000x numbers; never try to message those."""
    digits = re.sub(r"\D", "", address or "")
    return len(digits) < 8 or "0000000" in digits


def _clean(address: str) -> str:
    return re.sub(r"[^\d]", "", address)


class LogMessenger:
    """Local dev: records messages instead of sending them."""

    name = "log"

    def __init__(self) -> None:
        self.outbox: list[dict] = []

    async def send(self, to, text, *, template=None, params=None) -> SendResult:
        self.outbox.append({"to": to, "text": text, "template": template, "params": params})
        log.info("outbox message to %s: %s", mask_phone(to), text)
        return SendResult(True, id=f"log-{len(self.outbox)}")


class _HttpMessenger:
    def __init__(self, client: httpx.AsyncClient | None = None, retry_delay: float = 0.8) -> None:
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(5.0))
        self._retry_delay = retry_delay

    async def _post(self, url: str, **kwargs) -> httpx.Response | SendResult:
        last: str = ""
        for attempt in range(2):
            try:
                resp = await self._client.post(url, **kwargs)
                if resp.status_code < 500:
                    return resp
                last = f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                last = type(exc).__name__
            if attempt == 0:
                await asyncio.sleep(self._retry_delay)
        return SendResult(False, error=last)


class WhatsAppMessenger(_HttpMessenger):
    name = "whatsapp"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None, **kw) -> None:
        super().__init__(client, **kw)
        self._s = settings

    def build_payload(self, to: str, text: str, template: str | None, params: list[str] | None):
        base = {"messaging_product": "whatsapp", "to": _clean(to)}
        if template:
            return {
                **base,
                "type": "template",
                "template": {
                    "name": template,
                    "language": {"code": self._s.whatsapp_template_lang},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [{"type": "text", "text": p} for p in (params or [])],
                        }
                    ],
                },
            }
        return {**base, "type": "text", "text": {"body": text}}

    async def send(self, to, text, *, template=None, params=None) -> SendResult:
        if is_placeholder(to):
            return SendResult(False, error="recipient number not configured")
        url = (
            f"https://graph.facebook.com/{self._s.whatsapp_api_version}/"
            f"{self._s.whatsapp_phone_number_id}/messages"
        )
        resp = await self._post(
            url,
            json=self.build_payload(to, text, template, params),
            headers={"Authorization": f"Bearer {self._s.whatsapp_token}"},
        )
        if isinstance(resp, SendResult):
            return resp
        if resp.status_code >= 400:
            return SendResult(False, error=f"HTTP {resp.status_code}: {resp.text[:200]}")
        msgs = resp.json().get("messages") or [{}]
        return SendResult(True, id=msgs[0].get("id", ""))


class TwilioMessenger(_HttpMessenger):
    name = "twilio"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None, **kw) -> None:
        super().__init__(client, **kw)
        self._s = settings

    async def send(self, to, text, *, template=None, params=None) -> SendResult:
        if is_placeholder(to):
            return SendResult(False, error="recipient number not configured")
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/{self._s.twilio_account_sid}/Messages.json"
        )
        resp = await self._post(
            url,
            data={
                "From": self._s.twilio_whatsapp_from,
                "To": f"whatsapp:+{_clean(to)}",
                "Body": text,
            },
            auth=(self._s.twilio_account_sid, self._s.twilio_auth_token),
        )
        if isinstance(resp, SendResult):
            return resp
        if resp.status_code >= 400:
            return SendResult(False, error=f"HTTP {resp.status_code}: {resp.text[:200]}")
        return SendResult(True, id=resp.json().get("sid", ""))


class TelegramMessenger(_HttpMessenger):
    name = "telegram"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None, **kw) -> None:
        super().__init__(client, **kw)
        self._s = settings

    async def send(self, to, text, *, template=None, params=None) -> SendResult:
        if not to:
            return SendResult(False, error="chat id not configured")
        url = f"https://api.telegram.org/bot{self._s.telegram_bot_token}/sendMessage"
        resp = await self._post(url, json={"chat_id": to, "text": text})
        if isinstance(resp, SendResult):
            return resp
        if resp.status_code >= 400:
            return SendResult(False, error=f"HTTP {resp.status_code}")
        return SendResult(True, id=str(resp.json().get("result", {}).get("message_id", "")))


def build_messenger(settings: Settings) -> Messenger:
    return {
        "whatsapp": lambda: WhatsAppMessenger(settings),
        "twilio": lambda: TwilioMessenger(settings),
        "telegram": lambda: TelegramMessenger(settings),
        "log": LogMessenger,
    }[settings.messenger]()
