"""End-to-end smoke test against a running server (local or deployed).

    python scripts/smoke_call.py http://localhost:8080

Checks the pages load, then runs one typed call with the scripted model: fault -> cited
sources -> read-back -> yes -> work order. --serve uses the scripted test model (no keys, no
network); against a running server it uses whatever model that server is configured with.
"""

from __future__ import annotations

import asyncio
import json
import sys

import httpx
import websockets


async def main(base: str) -> int:
    async with httpx.AsyncClient(base_url=base, timeout=15) as http:
        for path in ("/healthz", "/", "/console/", "/app.js", "/console/console.js"):
            r = await http.get(path)
            print(f"GET {path:<22} {r.status_code}")
            if r.status_code != 200:
                return 1
        session = (await http.post("/api/session", json={})).json()

    ws_url = base.replace("http", "ws", 1) + f"/ws/call?token={session['token']}"
    seen: list[dict] = []

    async with websockets.connect(ws_url) as ws:
        async def wait(pred, label: str) -> dict:
            async with asyncio.timeout(15):
                while True:
                    msg = await ws.recv()
                    if isinstance(msg, bytes):
                        continue
                    ev = json.loads(msg)
                    seen.append(ev)
                    if pred(ev):
                        print(f"  ok  {label}")
                        return ev

        async def say(text: str) -> None:
            print(f"  >>  {text}")
            await ws.send(json.dumps({"type": "text", "text": text}))

        await wait(lambda e: e["type"] == "turn_end", "agent greeted")
        await say("Printer A1 la nozzle block aagudhu, under extrusion, clicking sound")
        src = await wait(lambda e: e["type"] == "sources", "sources found")
        for s in src["sources"][:3]:
            print(f"      cited: {s['citation']}")
        rb = await wait(lambda e: e["type"] == "readback", "read-back drafted")
        print(f"      {rb['text']}")
        await wait(lambda e: e["type"] == "turn_end", "read-back spoken")
        await say("illa, high priority")
        rb2 = await wait(lambda e: e["type"] == "readback", "corrected read-back")
        assert rb2["fields"]["priority"] == "high"
        await wait(lambda e: e["type"] == "turn_end", "corrected read-back spoken")
        await say("aamaam")
        done = await wait(lambda e: e["type"] == "caption" and "create aachu" in e.get("text", ""),
                          "work order filed")
        print(f"      agent: {done['text']}")
        await ws.send(json.dumps({"type": "end"}))
        end = await wait(lambda e: e["type"] == "call_ended", "call ended")
        print(f"      outcome: {end['outcome']}, work order: {end['wo_id']}")
    lat = [e["ttfa_ms"] for e in seen if e["type"] == "latency"]
    print(f"first-audio samples (scripted model, not real latency): {lat}")
    print("SMOKE OK")
    return 0


async def serve_and_check() -> int:
    """--serve: start a real uvicorn server in-process with demo data, then run the smoke test."""
    import os
    import socket

    import uvicorn

    os.environ.update(AUTO_SEED_DEMO="true", STORE_BACKEND="memory", LOG_LEVEL="WARNING",
                      LIVE_BACKEND="fake", EMBED_BACKEND="hash", TEXT_BACKEND="none",
                      MESSENGER="log", CHAT_ENABLED="true", OPEN_OPERATOR_ACCESS="true")
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port,
                                           log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.1)
    try:
        return await main(f"http://127.0.0.1:{port}")
    finally:
        server.should_exit = True
        await task


if __name__ == "__main__":
    import os

    if "--serve" in sys.argv:
        sys.exit(asyncio.run(serve_and_check()))
    default = os.environ.get("SMOKE_URL", "http://localhost:8080")
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else default)))
