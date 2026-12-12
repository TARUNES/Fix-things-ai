"""Verify Gemini Live access: model id, audio out, transcription and tool calling.

    python scripts/live_smoke.py [--model MODEL_ID] [--lang ta]

Reads GEMINI_API_KEY from .env (never printed). Tries the configured
LIVE_MODEL first, then known defaults, and writes the spoken reply of the
first model that works to var/live_smoke.wav.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):  # Tamil/Hindi transcripts on a Windows console
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.settings import settings  # noqa: E402
from app.voice.genai_live import GenAILiveBackend, describe_live_error, translate  # noqa: E402
from app.voice.live import AudioOut, OutputText, ToolCall, TurnComplete  # noqa: E402

TOOLS = [{"name": "resolve_machine", "description": "Find a machine by spoken name.",
          "parameters": {"type": "object", "properties": {"spoken_name": {"type": "string"}},
                         "required": ["spoken_name"]}}]
PROMPT = ("You are a factory maintenance assistant. Reply in one short sentence in the same "
          "language mix the operator uses. If a machine is named, call resolve_machine.")
LINES = {
    "ta": "Vanakkam. CNC 3 la spindle vibration irukku.",
    "hi": "Namaste. CNC 3 mein spindle vibration hai.",
    "en": "Hello. CNC 3 has spindle vibration.",
}


async def try_model(model: str, text: str, timeout: float = 30.0) -> dict:
    from google.genai import types  # noqa: PLC0415

    from app.voice.genai_live import build_live_config  # noqa: PLC0415

    backend = GenAILiveBackend(settings, model=model)
    client = backend._client_or_create()
    config = build_live_config(settings, PROMPT, TOOLS)
    audio = bytearray()
    out_text, tool_seen, first_audio = "", None, None
    t0 = time.monotonic()

    async def run() -> None:
        nonlocal out_text, tool_seen, first_audio
        async with client.aio.live.connect(model=model, config=config) as session:
            await session.send_realtime_input(text=text)
            for _ in range(3):  # tool call -> response -> spoken answer
                done = False
                async for msg in session.receive():
                    for ev in translate(msg):
                        if isinstance(ev, AudioOut):
                            first_audio = first_audio or (time.monotonic() - t0)
                            audio.extend(ev.data)
                        elif isinstance(ev, OutputText):
                            out_text += ev.text
                        elif isinstance(ev, ToolCall):
                            tool_seen = ev
                            await session.send_tool_response(function_responses=[
                                types.FunctionResponse(id=ev.id, name=ev.name, response={
                                    "status": "ok", "machine_id": "CNC-3",
                                    "machine_name": "CNC Mill 3"})])
                        elif isinstance(ev, TurnComplete):
                            done = True
                if done and audio:
                    break

    await asyncio.wait_for(run(), timeout)
    return {"audio": bytes(audio), "text": out_text.strip(), "tool": tool_seen,
            "first_audio_s": first_audio}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="", help="try only this model id")
    ap.add_argument("--lang", default="ta", choices=sorted(LINES))
    args = ap.parse_args()
    if not settings.gemini_api_key:
        print("Set GEMINI_API_KEY in .env first.")
        return 2
    models = [args.model] if args.model else settings.live_models()
    print(f"API version: {settings.resolved_live_api_version()} - trying {len(models)} model(s)")
    for model in models:
        print(f"- {model} ... ", end="", flush=True)
        try:
            res = await try_model(model, LINES[args.lang])
        except Exception as exc:  # noqa: BLE001 - report every failure readably
            print(f"FAILED ({describe_live_error(exc)[:220]})")
            continue
        if not res["audio"]:
            print("connected but no audio")
            continue
        out = ROOT / "var" / "live_smoke.wav"
        out.parent.mkdir(exist_ok=True)
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(res["audio"])
        print("OK")
        print(f"  audio: {len(res['audio']) / 48000:.1f} s, first chunk after "
              f"{res['first_audio_s'] or 0:.2f} s (includes connection) -> {out}")
        print(f"  transcript: {res['text'] or '(none)'}")
        tool = res["tool"]
        print(f"  tool call: {tool.name}({tool.args})" if tool else "  tool call: none")
        print(f"RESULT: OK model={model}")
        return 0
    print("RESULT: FAILED - no Live model worked for this key. The app keeps working with "
          "LIVE_BACKEND=fake (chat + push-to-talk).")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
