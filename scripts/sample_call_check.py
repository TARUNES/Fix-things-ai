"""Play the operator screen's sample calls against a REAL Gemini Live session.

    python scripts/sample_call_check.py            # every sample call
    python scripts/sample_call_check.py normal gap # some of them

Mirrors the browser's sample-call driver (app/static/app.js, "sample calls"):
wait for the greeting, send the operator line after the agent finishes
speaking, apply the correction after the read-back, tap Yes, hang up when the
work order is filed or a hazard is raised. Uses .env and a throwaway database;
never prints secrets.
"""
from __future__ import annotations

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

FILE_IT = {"ta": "Sari, work order podunga", "hi": "Theek hai, work order bana do",
           "en": "Okay, please file the work order", "te": "Sare, work order veyyandi",
           "kn": "Sari, work order haaki", "ml": "Sheri, work order idu"}


def run(client, sc: dict) -> dict:
    s = client.post("/api/session", json={"language": sc["lang"]}).json()
    st = {"started": False, "readback": False, "filed": False, "hazard": False, "idle": 0,
          "correction": sc.get("correction"), "reply": sc.get("reply"),
          "file_it": sc.get("expect") == "fix"}
    lines: list[str] = []
    t0 = time.monotonic()
    with client.websocket_connect(f"/ws/call?token={s['token']}") as ws:
        def say(text: str) -> None:
            st["idle"] = 0
            lines.append(f"  OPERATOR: {text}")
            ws.send_text(json.dumps({"type": "text", "text": text}))

        def step() -> bool:
            """Next scripted move; False means hang up."""
            if st["filed"] or st["hazard"]:
                return False
            if not st["started"]:
                st["started"] = True
                say(sc["transcript"])
                return True
            if st["readback"]:
                st["readback"] = False
                if st["correction"]:
                    c, st["correction"] = st["correction"], None
                    say(c)
                else:
                    lines.append("  OPERATOR: (taps Yes)")
                    ws.send_text(json.dumps({"type": "confirm"}))
                return True
            if st["reply"]:
                r, st["reply"] = st["reply"], None
                say(r)
                return True
            if st["file_it"] and st["idle"] == 0:
                st["idle"] = 1
                say(FILE_IT[sc["lang"]])
                return True
            return False

        audio = False
        text = ""
        while time.monotonic() - t0 < 120:
            msg = ws.receive()
            if msg.get("type") == "websocket.close":
                break
            if msg.get("bytes"):
                audio = True
                continue
            if msg.get("text") is None:
                continue
            ev = json.loads(msg["text"])
            kind = ev["type"]
            if kind == "caption" and ev.get("role") == "agent":
                text += ev["text"]
            elif kind == "readback_spoken":
                st["readback"] = True
            elif kind == "hazard":
                st["hazard"] = True
            elif kind == "action" and ev.get("tool") == "notification":
                st["filed"] = True
            elif kind == "error" and ev.get("code") == "live_unavailable":
                lines.append("  ERROR: live unavailable")
                break
            elif kind == "turn_end":
                if not audio and not text:
                    continue  # tool-only turn
                lines.append(f"  AGENT{'' if audio else ' (no audio)'}: {text.strip()}")
                audio, text = False, ""
                if not step():
                    break
        ws.send_text(json.dumps({"type": "end"}))
    return {"lines": lines, "filed": st["filed"], "hazard": st["hazard"],
            "seconds": round(time.monotonic() - t0, 1)}


def main(argv: list[str]) -> int:
    tmp = Path(tempfile.gettempdir()) / f"sfv_sample_{int(time.time())}.db"
    os.environ["SHOPFLOOR_DB"] = str(tmp)
    os.environ.setdefault("SHOPFLOOR_DISABLE_EMBED", "1")
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from app import demo_seed  # noqa: PLC0415
    demo_seed.seed_database(str(tmp))
    from app import main as app_main  # noqa: PLC0415
    if app_main.settings.live_backend != "genai" or not app_main.settings.gemini_api_key:
        print("Set LIVE_BACKEND=genai and GEMINI_API_KEY in .env first.")
        return 2
    wanted = set(argv)
    bad = 0
    with TestClient(app_main.app) as client:
        for sc in app_main.DEMO_SCENARIOS:
            if wanted and sc["id"] not in wanted:
                continue
            r = run(client, sc)
            ok = {"fix": r["filed"], "hazard": r["hazard"]}.get(sc["expect"], not r["filed"])
            if sc["expect"] == "clarify":
                ok = r["filed"]
            bad += not ok
            print(f"\n[{'OK' if ok else 'FAIL'}] {sc['id']} ({sc['expect']}) {r['seconds']}s  {sc['label']}")
            print("\n".join(r["lines"]))
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(str(tmp) + suffix)
        except OSError:
            pass
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
