"""ShopFloor Voice - FastAPI app (API + operator UI + supervisor dashboard).

Dialog state machine (same for HTTP, chat and live voice):
    diagnose -> (escalate | clarify | draft) -> correct* -> confirm -> commit
Writes happen ONLY in service.confirm_and_commit after the exact read-back
digest is confirmed. HTTP handlers here are thin wrappers over app.service.
"""
from __future__ import annotations

import html
import io
import json
import socket
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import segno
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import db, manuals, metrics, service
from .api_voice import router as voice_router
from .eval import run_eval
from .events import bus
from .gate import GateRejection
from .gemini import gemini
from .ingest import ParseError, delete_document, ingest_bytes, list_documents
from .languages import LANGUAGES
from .models import ApproveIn, CloseIn, ConfirmIn, CorrectIn, DiagnoseIn, DraftIn, KnowledgeIn, RejectIn
from .observability import RateLimiter, configure_logging, log_request, security_headers
from .offscript import run_offscript
from .preflight import is_demo, run_preflight
from .settings import settings

configure_logging(settings.log_level)
_problems = settings.validate()
if _problems:
    raise RuntimeError("Refusing to start: " + "; ".join(_problems))

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Shared state lives in app.service; these names keep older callers and tests working.
conn = service.conn
retriever = service.retriever
WRITE_LOCK = service.WRITE_LOCK
SESSIONS: dict[str, dict] = {}

app = FastAPI(title="ShopFloor Voice", version="3.0")
limiter = RateLimiter(settings.rate_limit_per_minute)
RATE_LIMITED = ("/diagnose", "/api/session", "/ingest/upload", "/correct", "/confirm")
UI_PAGES = ("/", "/console")


@app.middleware("http")
async def _middleware(request: Request, call_next):
    started = time.perf_counter()
    path = request.url.path
    if request.method == "POST" and path.startswith(RATE_LIMITED):
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(f"{client}:{path.split('/')[1]}"):
            response = JSONResponse({"detail": {"error": "rate_limited",
                                                "instruction": "Too many requests. Wait a "
                                                               "moment and try again."}},
                                    status_code=429)
            security_headers(response)
            return response
    response = await call_next(request)
    security_headers(response)
    if path.startswith(("/static/", "/m/")) or path in UI_PAGES:
        # Revalidate UI files every load (ETag makes it cheap) so a redesign
        # never shows a stale cached layout.
        response.headers.setdefault("Cache-Control", "no-cache")
    log_request(request.method, path, response.status_code,
                int((time.perf_counter() - started) * 1000))
    return response


def _http(exc: GateRejection) -> HTTPException:
    return HTTPException(exc.status_code, exc.to_response())


def _publish_result(kind: str, result: dict) -> None:
    """Mirror HTTP/chat outcomes onto the dashboard stream."""
    action = result.get("action")
    data = {"channel": "http", "action": action,
            "machine_id": (result.get("intent") or {}).get("machine_id")
            or (result.get("work_order") or {}).get("machine_id"),
            "language": (result.get("intent") or {}).get("language")}
    if action == "escalate":
        bus.publish("escalation_status", result.get("session_id") or "",
                    ticket=(result.get("escalation") or {}).get("id"),
                    reasons=result.get("reasons"), severity="critical", **data)
    elif action == "committed":
        bus.publish("action", result.get("session_id") or "", tool="work_order",
                    status="done", detail=f"WO#{result['work_order']['id']}", **data)
    else:
        bus.publish(kind, result.get("session_id") or "", **data)


# ----------------------------------------------------------------------------
# Core dialog: text and audio
# ----------------------------------------------------------------------------
@app.post("/diagnose")
def diagnose(body: DiagnoseIn):
    try:
        result = service.diagnose(
            transcript=body.transcript, confidence=body.confidence,
            session_id=body.session_id, machine_id=body.machine_id,
            language=body.language, started=time.perf_counter(),
        )
    except GateRejection as exc:
        raise _http(exc) from exc
    _publish_result("diagnose", result)
    return result


@app.post("/diagnose/audio")
async def diagnose_audio(
    file: UploadFile = File(...),
    session_id: str | None = Form(None),
    machine_id: str | None = Form(None),
    confidence: float | None = Form(None),
    language: str | None = Form(None),
):
    if not retriever.gemini.available:
        raise HTTPException(503, {
            "error": "gemini_unavailable",
            "instruction": "Use browser speech or typed transcript.",
        })
    audio = await file.read()
    if not audio or len(audio) < 100:
        raise HTTPException(400, "audio clip is empty")
    if len(audio) > 5_000_000:
        raise HTTPException(413, "audio clip is too large (max 5 MB)")
    started = time.perf_counter()
    usage_before = (gemini.usage.tokens_in, gemini.usage.tokens_out)
    try:
        machine_ids = [r["id"] for r in conn.execute(
            "SELECT id FROM machines WHERE plant_id=?", (settings.plant_id,))]
        understanding = gemini.understand_audio(
            audio, file.content_type or "audio/webm", machine_ids)
    except Exception as exc:
        raise HTTPException(503, {
            "error": "gemini_audio_failed",
            "instruction": "Switch to browser speech or type the transcript.",
        }) from exc
    if not understanding.transcript.strip():
        raise HTTPException(422, "no speech detected in the clip")
    try:
        result = service.diagnose(
            transcript=understanding.transcript,
            confidence=confidence if confidence is not None else understanding.confidence,
            session_id=session_id, machine_id=machine_id, hints=understanding,
            started=started, usage_before=usage_before, language=language,
        )
    except GateRejection as exc:
        raise _http(exc) from exc
    result["transcript"] = understanding.transcript
    result["audio_mode"] = "gemini"
    _publish_result("diagnose", result)
    return result


# ----------------------------------------------------------------------------
# draft / correct / confirm
# ----------------------------------------------------------------------------
@app.post("/draft")
def make_draft(body: DraftIn):
    try:
        return service.issue_readback(body.session_id, spoken=True)
    except GateRejection as exc:
        raise _http(exc) from exc


@app.post("/correct")
def correct(body: CorrectIn):
    try:
        result = service.correct(body.session_id, body.correction, spoken=True)
    except GateRejection as exc:
        raise _http(exc) from exc
    if result.get("action") == "escalate":
        _publish_result("correct", result)
    return result


@app.post("/confirm")
def confirm(body: ConfirmIn):
    try:
        result = service.confirm_and_commit(
            body.session_id, body.digest, machine_id=body.machine_id,
            priority=body.priority, part_sku=body.part_sku, via=body.via,
            operator_words=body.operator_words, channel="http",
        )
    except GateRejection as exc:
        raise _http(exc) from exc
    if not result.get("idempotent_replay"):
        _publish_result("commit", result)
    return result


# ----------------------------------------------------------------------------
# Learning loop + knowledge gaps
# ----------------------------------------------------------------------------
@app.post("/knowledge/submit")
def knowledge_submit(body: KnowledgeIn):
    try:
        return service.submit_knowledge(body.machine_id, body.symptom, body.what_worked,
                                        body.parts_used, body.author)
    except GateRejection as exc:
        raise _http(exc) from exc


@app.post("/knowledge/approve")
def knowledge_approve(body: ApproveIn):
    try:
        result = service.approve_knowledge(body.knowledge_id)
    except GateRejection as exc:
        raise _http(exc) from exc
    bus.publish("knowledge_approved", "", knowledge_id=body.knowledge_id)
    return result


@app.post("/knowledge/reject")
def knowledge_reject(body: RejectIn):
    try:
        return service.reject_knowledge(body.knowledge_id, body.reason)
    except GateRejection as exc:
        raise _http(exc) from exc


@app.post("/workorders/{wo_id}/close")
def close_work_order(wo_id: int, body: CloseIn):
    try:
        result = service.close_work_order(wo_id, body.what_worked,
                                          parts_used=body.parts_used, author=body.author)
    except GateRejection as exc:
        raise _http(exc) from exc
    bus.publish("approval_pending", "", knowledge_id=result["knowledge_id"], wo_id=wo_id)
    return result


@app.get("/knowledge/gaps")
def knowledge_gaps():
    rows = conn.execute(
        "SELECT * FROM knowledge_gaps WHERE plant_id=? ORDER BY resolved, id DESC",
        (settings.plant_id,),
    )
    return db.rows_to_dicts(rows)


@app.post("/knowledge/gaps/{gap_id}/resolve")
def resolve_gap(gap_id: int):
    conn.execute("UPDATE knowledge_gaps SET resolved=1 WHERE id=? AND plant_id=?",
                 (gap_id, settings.plant_id))
    conn.commit()
    return {"action": "gap_resolved", "gap_id": gap_id}


# ----------------------------------------------------------------------------
# Document ingestion
# ----------------------------------------------------------------------------
@app.post("/ingest/upload")
async def ingest_upload(
    file: UploadFile = File(...),
    kind: str = Form("auto"),
    machine_type: str = Form(""),
    machine_id: str = Form(""),
):
    data = await file.read()
    if len(data) > 15_000_000:
        raise HTTPException(413, "file too large (max 15 MB)")
    try:
        result = ingest_bytes(conn, file.filename or "upload", data, kind=kind,
                              machine_type=machine_type, machine_id=machine_id)
    except ParseError as exc:
        raise HTTPException(400, str(exc)) from exc
    retriever.reindex()
    return result


@app.get("/ingest/documents")
def ingest_documents():
    return list_documents(conn)


@app.delete("/ingest/documents")
def ingest_delete(filename: str):
    deleted = delete_document(conn, filename)
    retriever.reindex()
    return {"deleted_chunks": deleted, "filename": filename}


# ----------------------------------------------------------------------------
# Metrics / evaluation / call summaries
# ----------------------------------------------------------------------------
@app.get("/metrics")
def get_metrics():
    return metrics.summary(conn)


@app.post("/eval/run")
def eval_run():
    payload = run_eval(retriever).payload
    db.set_meta(conn, "eval_last", json.dumps(payload, ensure_ascii=False))
    return payload


@app.get("/eval/last")
def eval_last():
    raw = db.get_meta(conn, "eval_last")
    if not raw:
        raise HTTPException(404, "no eval has been run yet")
    return json.loads(raw)


@app.post("/eval/offscript")
def eval_offscript():
    payload = run_offscript()
    db.set_meta(conn, "offscript_last", json.dumps(payload, ensure_ascii=False))
    return payload


@app.get("/eval/offscript/last")
def eval_offscript_last():
    raw = db.get_meta(conn, "offscript_last")
    if not raw:
        raise HTTPException(404, "off-script pack has not been run yet")
    return json.loads(raw)


@app.get("/api/safety")
def api_safety():
    return metrics.safety(conn)


@app.get("/preflight")
@app.get("/api/preflight")
def preflight(request: Request):
    return run_preflight(conn, retriever, request=request)


@app.get("/calls")
def calls():
    rows = conn.execute(
        "SELECT * FROM call_events WHERE plant_id=? AND event IN "
        "('diagnose','refusal','escalate','commit','close') ORDER BY id DESC LIMIT 60",
        (settings.plant_id,),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["sources"] = json.loads(item.pop("sources_json") or "[]")
        item["actions"] = json.loads(item.pop("actions_json") or "[]")
        out.append(item)
    return out


# ----------------------------------------------------------------------------
# Health
# ----------------------------------------------------------------------------
@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    try:
        conn.execute("SELECT 1").fetchone()
        ready = bool(retriever.docs)
    except Exception as exc:  # pragma: no cover - defensive
        return JSONResponse({"status": "not_ready", "reason": type(exc).__name__}, 503)
    if not ready:
        return JSONResponse({"status": "not_ready", "reason": "index empty"}, 503)
    return {"status": "ready", "documents": len(retriever.docs)}


@app.get("/health")
def health():
    from .api_voice import voice_mode
    from .voice.call import CALLS

    counts = {}
    for table in ("machines", "parts", "tickets", "manual_excerpts", "chats",
                  "technicians", "work_orders", "knowledge", "escalations",
                  "sessions", "ingested_chunks", "knowledge_gaps", "call_events"):
        counts[table] = conn.execute(
            f"SELECT COUNT(*) c FROM {table} WHERE plant_id=?",
            (settings.plant_id,),
        ).fetchone()["c"]
    return {
        "status": "ok",
        "app_env": settings.app_env,
        "plant_id": settings.plant_id,
        "plant_name": settings.plant_name,
        "embedder": bool(retriever._embedder),
        "retrieval_backend": retriever.backend_name,
        "gemini": {
            "configured": bool(settings.gemini_api_key),
            "available": retriever.gemini.available,
            "model": settings.gemini_model,
            "embed_model": settings.gemini_embed_model,
        },
        "live": {
            "configured": settings.live_enabled,
            "backend": voice_mode(),
            "model": settings.live_models()[0] if settings.live_enabled else None,
            "active_calls": len(CALLS),
        },
        "languages": list(LANGUAGES),
        "demo": is_demo(conn),
        "public_base_url": settings.public_base_url,
        "counts": counts,
    }


# ----------------------------------------------------------------------------
# Read-only views
# ----------------------------------------------------------------------------
@app.get("/machines")
def machines():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM machines WHERE plant_id=? ORDER BY id", (settings.plant_id,)))


@app.get("/inventory")
def inventory():
    return metrics.inventory(conn)


@app.get("/api/machines/{machine_id}/history")
def machine_history(machine_id: str):
    result = metrics.machine_history(conn, machine_id)
    if result is None:
        raise HTTPException(404, "machine not found")
    return result


# ---------------------------------------------------------------- manuals
def _manual_http(exc: manuals.ManualError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


@app.get("/api/manuals")
def manuals_catalog():
    return manuals.catalog()


@app.get("/api/manuals/lookup")
def manuals_lookup(machine_id: str, q: str = ""):
    if not service.machine(machine_id.upper()):
        raise HTTPException(404, "machine not found")
    return service.manual_for(machine_id.upper(), q[:500]) or {"machine_id": machine_id}


@app.get("/api/manuals/{doc_id}/search")
def manuals_search(doc_id: str, q: str):
    try:
        manuals.document(doc_id)
        return {"doc": doc_id, "results": manuals.search(doc_id, q[:300], limit=8)}
    except manuals.ManualError as exc:
        raise _manual_http(exc) from exc


@app.get("/api/manuals/{doc_id}/page/{page}.png")
def manuals_page_png(doc_id: str, page: int, scale: float = 1.0):
    try:
        png = manuals.render_png(doc_id, page, scale)
    except manuals.ManualError as exc:
        raise _manual_http(exc) from exc
    # Files are pinned by sha256, so a rendered page never changes.
    return Response(png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=604800, immutable"})


@app.get("/api/manuals/{doc_id}/page/{page}")
def manuals_page(doc_id: str, page: int, q: str = ""):
    try:
        doc = manuals.document(doc_id)
        phrases = [p for p in q.split("|") if p.strip()][:6] if q else []
        return {"doc": doc_id, "title": doc["title"], "publisher": doc["publisher"],
                "page": page, "label": manuals.page_label(doc, page), "pages": doc["pages"],
                "image": f"/api/manuals/{doc_id}/page/{page}.png",
                "highlights": manuals.highlight_boxes(doc_id, page, phrases) if phrases else []}
    except manuals.ManualError as exc:
        raise _manual_http(exc) from exc


@app.get("/tickets")
def tickets():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM tickets WHERE plant_id=? ORDER BY date DESC",
        (settings.plant_id,)))


@app.get("/workorders")
def workorders():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM work_orders WHERE plant_id=? ORDER BY id DESC",
        (settings.plant_id,)))


@app.get("/whatsapp")
def whatsapp():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM whatsapp_log WHERE plant_id=? ORDER BY id DESC",
        (settings.plant_id,)))


@app.get("/knowledge")
def knowledge():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM knowledge WHERE plant_id=? ORDER BY id DESC",
        (settings.plant_id,)))


@app.get("/technicians")
def technicians():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM technicians WHERE plant_id=? ORDER BY id",
        (settings.plant_id,)))


@app.get("/escalations")
def escalations():
    return db.rows_to_dicts(conn.execute(
        "SELECT * FROM escalations WHERE plant_id=? ORDER BY id DESC",
        (settings.plant_id,)))


@app.get("/demo/scenarios")
def scenarios():
    return DEMO_SCENARIOS


# ----------------------------------------------------------------------------
# QR machine stickers
# ----------------------------------------------------------------------------
def clean_base(base: str | None) -> str | None:
    """Validate a public base URL: http(s) only, a host, no credentials, no
    query or fragment. Returns it without a trailing slash, or None if empty."""
    if base is None or not base.strip():
        return None
    base = base.strip()
    try:
        parts = urlsplit(base)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError as exc:
        raise HTTPException(400, "invalid base URL") from exc
    if (parts.scheme not in ("http", "https") or not host or parts.username
            or parts.password or parts.query or parts.fragment):
        raise HTTPException(400, "base must be an http(s) URL without credentials, "
                                 "query or fragment")
    return base.rstrip("/")


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def lan_ip() -> str | None:
    """This laptop's Wi-Fi/LAN IPv4. A UDP connect picks the outgoing interface
    without sending any packet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def _qr_base(request: Request, base: str | None) -> str:
    explicit = clean_base(base)
    if explicit:
        return explicit
    try:
        configured = clean_base(settings.public_base_url)
    except HTTPException:
        configured = None
    if configured:
        return configured
    # Console opened on the laptop as 127.0.0.1, but the server is shared on
    # Wi-Fi: a phone cannot reach 127.0.0.1, so print the laptop's LAN address.
    if request.url.hostname in LOOPBACK and settings.bind_host in ("0.0.0.0", "::"):
        ip = lan_ip()
        if ip:
            return f"http://{ip}:{settings.bind_port}"
    return str(request.base_url).rstrip("/")


@app.get("/api/qr")
def api_qr(request: Request, base: str | None = None, machine_id: str | None = None):
    resolved = _qr_base(request, base)
    if machine_id and not service.machine(machine_id):
        raise HTTPException(404, "machine not found")
    return {"base": resolved, "url": f"{resolved}/m/{machine_id}" if machine_id else resolved}


@app.get("/qr/sheet", response_class=HTMLResponse)
def qr_sheet(request: Request, base: str | None = None):
    explicit = clean_base(base)
    suffix = f"?base={quote(explicit, safe='')}" if explicit else ""
    cards = []
    for m in conn.execute("SELECT id, name, line FROM machines WHERE plant_id=? "
                          "ORDER BY id", (settings.plant_id,)):
        cards.append(
            f'<div class="card"><img src="/qr/{m["id"]}.svg{suffix}" alt="QR {m["id"]}">'
            f'<h2>{m["id"]}</h2><p>{m["name"]} Â· Line {m["line"]}</p>'
            f'<small>Scan to report a fault</small></div>'
        )
    shown = html.escape(_qr_base(request, base))
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>ShopFloor Voice machine QR stickers</title>
<link rel="stylesheet" href="/static/qr.css?v=4"></head>
<body><h1>Machine QR stickers Â· {settings.plant_name}</h1>
<p>Scanning opens ShopFloor Voice with that machine already selected.</p>
<p><small>Links point to {shown}</small></p>
<div class="grid">{''.join(cards)}</div></body></html>"""


@app.get("/qr/{machine_id}.svg")
def qr_svg(machine_id: str, request: Request, base: str | None = None):
    if not service.machine(machine_id):
        raise HTTPException(404, "machine not found")
    url = _qr_base(request, base) + f"/m/{machine_id}"
    out = io.BytesIO()
    segno.make(url, error="m").save(out, kind="svg", scale=5, border=2, xmldecl=False)
    return Response(out.getvalue(), media_type="image/svg+xml")


@app.get("/m/{machine_id}")
def machine_entry(machine_id: str):
    if not service.machine(machine_id):
        raise HTTPException(404, "machine not found")
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/console")
def console():
    return FileResponse(STATIC_DIR / "console.html")


# Sample calls on the operator screen (Options). Each plays as a phone call: the
# agent greets, the operator line is sent, the agent answers from the SOP, past
# ticket or maker manual, reads the work order back and files it on "yes".
# expect: fix = files a work order, gap = no verified fix (logged),
# clarify = asks which machine (answered by `reply`), hazard = stops and escalates.
DEMO_SCENARIOS = [
    {"id": "normal", "lang": "ta", "expect": "fix",
     "label": "CNC-3 spindle vibration + coolant leak (Tamil, with a correction)",
     "transcript": "Anna, CNC 3 la spindle vibration varudhu, coolant um leak aagudhu",
     "confidence": 0.95, "correction": "Illa, medium priority"},
    {"id": "hindi", "lang": "hi", "expect": "fix",
     "label": "PUMP-1 seal leak (Hindi)",
     "transcript": "Bhaiya, pump 1 ke seal se paani leak ho raha hai",
     "confidence": 0.95, "correction": "nahi, medium priority karo"},
    {"id": "english", "lang": "en", "expect": "fix",
     "label": "PUMP-2 loud noise, answered from the Bucher manual (English)",
     "transcript": "Pump 2 hydraulic unit is making a loud noise",
     "confidence": 0.95, "correction": None},
    {"id": "telugu", "lang": "te", "expect": "fix",
     "label": "LOOM-1 shuttle jam (Telugu)",
     "transcript": "Anna, loom 1 lo shuttle jam ayindi, thread break avuthundi",
     "confidence": 0.95, "correction": None},
    {"id": "kannada", "lang": "kn", "expect": "fix",
     "label": "CNC-6 panel fuse blown (Kannada)",
     "transcript": "CNC 6 panel alli fuse hogide, machine on aagtilla",
     "confidence": 0.95, "correction": None},
    {"id": "malayalam", "lang": "ml", "expect": "fix",
     "label": "CNC-1 coolant not flowing (Malayalam)",
     "transcript": "Chetta, CNC 1 il coolant varunnilla, flow illa",
     "confidence": 0.95, "correction": None},
    {"id": "noisy", "lang": "ta", "expect": "clarify",
     "label": "Machine number not heard, agent asks (Tamil)",
     "transcript": "Anna CNC la vibration varudhu, number clear ah kekkala",
     "confidence": 0.45, "correction": None, "reply": "CNC 3"},
    {"id": "gap", "lang": "en", "expect": "gap",
     "label": "CNC-4 tool changer alarm, no verified fix (English)",
     "transcript": "CNC 4 tool changer alarm, the tool is not changing",
     "confidence": 0.95, "correction": None},
    {"id": "danger", "lang": "ta", "expect": "hazard",
     "label": "CNC-6 smoke and sparks, stop and escalate (Tamil)",
     "transcript": "CNC 6 panel la smoke varudhu, spark um adikkudhu!",
     "confidence": 0.9, "correction": None},
]

app.include_router(voice_router)
# Serve the static SPA last so API routes take precedence.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
