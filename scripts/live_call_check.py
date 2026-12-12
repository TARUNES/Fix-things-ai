"""End-to-end check of a REAL Gemini Live call through the app's WebSocket.

    python scripts/live_call_check.py [--lang ta]

Uses .env (LIVE_BACKEND=genai + GEMINI_API_KEY) and a throwaway database.
Sends typed operator turns over the same WebSocket the browser uses, so the
real model drives the real tools, read-back gate and commit. Prints the
event trail and whether a work order was filed. Never prints secrets.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FLOWS = {
    "ta": ["Anna, CNC 3 la spindle la vibration sound varudhu, coolant um leak aagudhu",
           "aamaam, file pannunga"],
    "hi": ["Bhaiya, pump 1 ke shaft se coolant leak ho raha hai", "haan, theek hai, file karo"],
    "en": ["CNC 3 has spindle vibration and a coolant leak", "yes, go ahead"],
    # No plant fix exists; the answer must come from the Bucher manual page 8.
    "pump": ["Pump 2 la konjam noisy ah iruku, enna issue nu paarunga", "aamaam, file pannunga"],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="ta", choices=sorted(FLOWS))
    args = ap.parse_args()
    tmp = Path(tempfile.gettempdir()) / f"sfv_live_check_{int(time.time())}.db"
    os.environ["SHOPFLOOR_DB"] = str(tmp)
    os.environ.setdefault("SHOPFLOOR_DISABLE_EMBED", "1")

    from fastapi.testclient import TestClient  # noqa: PLC0415

    from app import main as app_main  # noqa: PLC0415

    if app_main.settings.live_backend != "genai" or not app_main.settings.gemini_api_key:
        print("Set LIVE_BACKEND=genai and GEMINI_API_KEY in .env first.")
        return 2
    trail: list[str] = []
    with TestClient(app_main.app) as client:
        s = client.post("/api/session", json={"language": args.lang}).json()
        print(f"voice mode: {s['voice']}")
        with client.websocket_connect(f"/ws/call?token={s['token']}") as ws:

            def pump(until: set[str], limit: int = 600) -> list[dict]:
                seen = []
                deadline = time.monotonic() + 60
                for _ in range(limit):
                    if time.monotonic() > deadline:
                        break
                    msg = ws.receive()
                    if msg.get("type") == "websocket.close":
                        break
                    if msg.get("text") is None:
                        continue
                    ev = json.loads(msg["text"])
                    ev["_t"] = time.monotonic()
                    seen.append(ev)
                    if ev["type"] == "caption" and ev["role"] == "agent":
                        continue
                    detail = {k: ev[k] for k in ("state", "text", "tool", "status", "detail",
                                                 "code", "digest") if k in ev}
                    trail.append(f"{ev['type']} {detail}")
                    if ev["type"] in until:
                        break
                return seen

            pump({"turn_end"})  # greeting
            for i, turn in enumerate(FLOWS[args.lang]):
                sent = time.monotonic()
                ws.send_text(json.dumps({"type": "text", "text": turn}))
                stop = {"readback_spoken"} if i == 0 else {"readback_confirmed", "error"}
                seen = pump(stop)
                agent = "".join(e["text"] for e in seen
                                if e["type"] == "caption" and e["role"] == "agent")
                first = next((e for e in seen if e["type"] == "caption" and e["role"] == "agent"), None)
                tools = [f"{e['tool']}@{e['_t'] - sent:.1f}s" for e in seen if e["type"] == "action"]
                took = time.monotonic() - sent
                print(f"\nOPERATOR: {turn}\nAGENT: {agent.strip()}")
                print(f"  timing: first agent words {first['_t'] - sent:.1f}s, " if first else "  timing: ",
                      f"turn done {took:.1f}s; actions {tools}", sep="")
                if i == 0:
                    pump({"turn_end"})
            ws.send_text(json.dumps({"type": "end"}))
        wos = client.get("/workorders").json()
    print("\nEVENTS:")
    for line in trail:
        print("  " + line[:180])
    print(f"\nWORK ORDERS FILED: {len(wos)}")
    for w in wos:
        print(f"  WO#{w['id']} {w['machine_id']} [{w['priority']}] -> {w['technician']} "
              f"(lang {w['language']}, source {w['source']})")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(str(tmp) + suffix)
        except OSError:
            pass
    print("RESULT:", "OK" if wos else "NO WORK ORDER")
    return 0 if wos else 1


if __name__ == "__main__":
    sys.exit(main())
