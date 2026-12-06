"""Check the keys in .env against the real services. Prints results, never the secrets.

    python scripts/check_keys.py

1. Gemini: tries the key on the Gemini API (AI Studio) and on Vertex AI express mode, and tells
   you which one to use (GEMINI_VERTEX=false or true). Also checks embeddings.
2. Telegram: checks the bot token and lists everyone who has messaged the bot, with the chat ID
   to put in SUPERVISOR_CONTACT or in a technician's "Telegram chat" field.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402


def check_gemini(key: str) -> None:
    from google import genai
    from google.genai import types

    print("== Gemini")
    if not key:
        print("   GEMINI_API_KEY is empty in .env")
        return
    working = None
    offline = False
    for label, vertex in (("Gemini API (AI Studio)", False), ("Vertex AI express mode", True)):
        try:
            client = genai.Client(api_key=key, vertexai=True) if vertex else genai.Client(api_key=key)
            r = client.models.generate_content(model="gemini-2.5-flash", contents="Reply with: ok")
            print(f"   {label}: works ({(r.text or '').strip()[:10]!r})")
            working = working or (vertex, client)
        except Exception as exc:
            offline = offline or isinstance(exc, httpx.ConnectError)
            print(f"   {label}: no ({type(exc).__name__}: {str(exc)[:120]})")
    if not working and offline:
        print("   No network connection to Google. This says nothing about the key; "
              "check your internet or proxy and run again.")
        return
    if not working:
        print("   The key works on neither endpoint. Create a new one at aistudio.google.com/apikey")
        return
    vertex, client = working
    print(f"   -> set GEMINI_VERTEX={'true' if vertex else 'false'} in .env")
    try:
        e = client.models.embed_content(
            model="gemini-embedding-001", contents=["spindle bearing vibration"],
            config=types.EmbedContentConfig(output_dimensionality=768))
        print(f"   embeddings: works ({len(e.embeddings[0].values)} dimensions)")
    except Exception as exc:
        print(f"   embeddings: no ({type(exc).__name__}: {str(exc)[:120]})")


def check_telegram(token: str) -> None:
    print("== Telegram")
    if not token:
        print("   TELEGRAM_BOT_TOKEN is empty in .env")
        return
    base = f"https://api.telegram.org/bot{token}"
    try:
        me = httpx.get(f"{base}/getMe", timeout=10).json()
    except httpx.HTTPError as exc:
        print(f"   cannot reach Telegram ({type(exc).__name__})")
        return
    if not me.get("ok"):
        print(f"   token rejected: {me.get('description')}")
        return
    print(f"   bot works: @{me['result']['username']}")
    updates = httpx.get(f"{base}/getUpdates", timeout=10).json().get("result", [])
    chats = {}
    for u in updates:
        msg = u.get("message") or u.get("edited_message") or {}
        chat = msg.get("chat")
        if chat:
            name = chat.get("title") or " ".join(
                x for x in (chat.get("first_name"), chat.get("last_name")) if x)
            chats[chat["id"]] = name or chat.get("username", "")
    if not chats:
        print(f"   nobody has messaged the bot yet. Each person: open t.me/{me['result']['username']}, "
              "press Start, send 'hi', then run this again.")
    for cid, name in chats.items():
        print(f"   chat id {cid:<14} {name}")
    if chats:
        print("   -> put the supervisor's id in SUPERVISOR_CONTACT, and each technician's id in")
        print("      console > Setup > Technicians > Telegram chat. Set MESSENGER=telegram.")


if __name__ == "__main__":
    s = Settings()
    check_gemini(s.gemini_api_key)
    check_telegram(s.telegram_bot_token)
