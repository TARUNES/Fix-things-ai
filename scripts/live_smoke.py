"""Verify Gemini Live access: model ID, audio out, transcription and tool calling.

    python scripts/live_smoke.py [--model MODEL_ID]

Uses GEMINI_API_KEY (or GOOGLE_CLOUD_PROJECT) from .env.
Writes the model's reply to var/live_smoke.wav so you can listen to it.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai  # noqa: E402

from app.config import Settings  # noqa: E402
from app.voice.genai_live import build_live_config, translate  # noqa: E402
from app.voice.live import AudioOut, OutputText, ToolCall, TurnComplete  # noqa: E402

TOOLS = [{"name": "resolve_machine", "description": "Find a machine by spoken name.",
          "parameters": {"type": "object", "properties": {"spoken_name": {"type": "string"}},
                         "required": ["spoken_name"]}}]
PROMPT = "Reply in one short Tanglish sentence. If a machine is named, call resolve_machine."


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="", help="override LIVE_MODEL from .env")
    args = ap.parse_args()

    from app.genai_client import endpoint, live_model, make_client

    settings = Settings()  # reads .env: GEMINI_API_KEY or GOOGLE_CLOUD_PROJECT
    if args.model:
        settings = settings.model_copy(update={"live_model": args.model})
    if not (settings.gemini_api_key or settings.google_cloud_project):
        print("Set GEMINI_API_KEY (or GOOGLE_CLOUD_PROJECT) in .env")
        return 2
    from app.genai_client import live_api_version
    from app.voice.call import describe_live_error

    model = live_model(settings)
    client = make_client(settings, location=settings.live_location,
                         api_version=live_api_version(settings))
    config = build_live_config(settings, PROMPT, TOOLS)
    audio = bytearray()
    text, tool_seen = "", None
    print(f"Connecting: endpoint={endpoint(settings)} model={model}")
    t0 = time.monotonic()
    first_audio = None
    try:
        async with client.aio.live.connect(model=model, config=config) as session:
            await session.send_realtime_input(text="Vanakkam. CNC 3 la vibration irukku.")
            for _ in range(3):  # up to three model turns (tool call -> response -> answer)
                done = False
                async for msg in session.receive():
                    for ev in translate(msg):
                        if isinstance(ev, AudioOut):
                            first_audio = first_audio or time.monotonic() - t0
                            audio += ev.data
                        elif isinstance(ev, OutputText):
                            text += ev.text
                        elif isinstance(ev, ToolCall):
                            tool_seen = ev
                            await session.send_tool_response(function_responses=[
                                genai.types.FunctionResponse(id=ev.id, name=ev.name, response={
                                    "status": "ok", "machine_id": "cnc-3", "machine_name": "CNC 3"})])
                        elif isinstance(ev, TurnComplete):
                            done = True
                if done and audio:
                    break
    except Exception as exc:
        print(f"FAILED: {describe_live_error(exc)}")
        print("Check: the key is valid, the model ID is current (ai.google.dev/gemini-api/docs/"
              "models), and GEMINI_VERTEX matches the key type (run scripts/check_keys.py).")
        return 1

    out = Path("var/live_smoke.wav")
    out.parent.mkdir(exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(audio))
    print(f"Audio: {len(audio) / 48000:.1f} s  (first chunk after {first_audio or 0:.2f} s, "
          f"includes connection setup) -> {out}")
    print(f"Transcript: {text.strip() or '(none)'}")
    print(f"Tool call: {tool_seen.name}({tool_seen.args})" if tool_seen else "Tool call: none")
    ok = bool(audio)
    print("RESULT:", "OK" if ok else "NO AUDIO")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
