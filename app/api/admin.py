"""Admin setup: machines, technicians, inventory, documents and thresholds."""

from __future__ import annotations

import asyncio
import csv
import io

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from app.api.deps import get_container, require_supervisor
from app.container import Container
from app.domain.models import InventoryItem, Machine, Technician, now_iso
from app.ingest.pipeline import delete_document, doc_id_for, ingest_document

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_supervisor)])

MODELS = {"machines": Machine, "technicians": Technician, "inventory": InventoryItem}
LIST_FIELDS = {"aliases", "skills", "machine_compat"}
MAX_UPLOAD = 25 * 1024 * 1024


def _model(coll: str):
    if coll not in MODELS:
        raise HTTPException(404, "unknown collection")
    return MODELS[coll]


# ---------------------------------------------------------------- documents
@router.get("/documents/list")
async def documents(c: Container = Depends(get_container)) -> list[dict]:
    docs = await asyncio.to_thread(c.store.list, "documents", None, "uploaded_at", True)
    return docs


@router.post("/documents/upload")
async def upload(file: UploadFile = File(...), source_type: str = Form(...),
                 machine_type: str = Form(""), machine_id: str = Form(""),
                 title: str = Form(""), c: Container = Depends(get_container)) -> dict:
    if source_type not in ("manual", "ticket", "chat"):
        raise HTTPException(422, "source_type must be manual, ticket or chat")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (25 MB max)")
    name = file.filename or "upload"
    ref = await asyncio.to_thread(c.blobs.save, f"{doc_id_for(name, source_type)}-{name}", data)
    rec = await asyncio.to_thread(
        ingest_document, c.store, c.embedder, filename=name, data=data, source_type=source_type,
        machine_type=machine_type.strip().lower(), machine_id=machine_id.strip(),
        title=title.strip(), blob_ref=ref)
    return rec.to_doc()


@router.delete("/documents/{doc_id}")
async def remove_document(doc_id: str, c: Container = Depends(get_container)) -> dict:
    doc = c.store.get("documents", doc_id)
    if not doc:
        raise HTTPException(404, "document not found")
    removed = await asyncio.to_thread(delete_document, c.store, doc_id)
    if doc.get("blob_ref"):
        await asyncio.to_thread(c.blobs.delete, doc["blob_ref"])
    return {"ok": True, "chunks_removed": removed}


@router.post("/documents/{doc_id}/reindex")
async def reindex(doc_id: str, c: Container = Depends(get_container)) -> dict:
    doc = c.store.get("documents", doc_id)
    if not doc or not doc.get("blob_ref"):
        raise HTTPException(404, "original file not stored; upload it again")
    data = await asyncio.to_thread(c.blobs.load, doc["blob_ref"])
    rec = await asyncio.to_thread(
        ingest_document, c.store, c.embedder, filename=doc["filename"], data=data,
        source_type=doc["source_type"], machine_type=doc.get("machine_type", ""),
        machine_id=doc.get("machine_id", ""), blob_ref=doc["blob_ref"])
    return rec.to_doc()


# ---------------------------------------------------------------- thresholds
_EDITABLE = {
    "downtime_escalation_minutes": (int, 1, 100000),
    "retrieval_min_score": (float, 0.0, 1.0),
    "max_session_seconds": (int, 60, 3600),
    "unintelligible_limit": (int, 1, 10),
    "vad_silence_ms": (int, 200, 3000),
}
_EDITABLE_TEXT = {"supervisor_contact", "plant_name", "greeting", "live_language_hint"}
_EDITABLE_BOOL = {"chat_enabled", "call_enabled"}
# Prebuilt Gemini Live voices (see the Live API docs for the current list).
VOICES = ["Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr"]
_EDITABLE_CHOICE = {
    "live_voice": VOICES,
    "vad_start_sensitivity": ["low", "high"],
    "vad_end_sensitivity": ["low", "high"],
}


@router.get("/settings/runtime")
async def get_runtime(c: Container = Depends(get_container)) -> dict:
    return {**c.runtime(), "choices": {"live_voice": VOICES, "vad": ["low", "high"]}}


@router.put("/settings/runtime")
async def put_runtime(body: dict = Body(...), c: Container = Depends(get_container)) -> dict:
    clean: dict = {}
    for key, value in body.items():
        if key in _EDITABLE:
            kind, lo, hi = _EDITABLE[key]
            try:
                number = kind(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, f"{key} must be a number") from exc
            if not lo <= number <= hi:
                raise HTTPException(422, f"{key} must be between {lo} and {hi}")
            clean[key] = number
        elif key in _EDITABLE_TEXT:
            clean[key] = str(value).strip()[:300 if key == "greeting" else 80]
        elif key in _EDITABLE_BOOL:
            if not isinstance(value, bool):
                raise HTTPException(422, f"{key} must be true or false")
            clean[key] = value
        elif key in _EDITABLE_CHOICE:
            if value not in _EDITABLE_CHOICE[key]:
                raise HTTPException(422, f"{key} must be one of {_EDITABLE_CHOICE[key]}")
            clean[key] = value
        else:
            raise HTTPException(422, f"{key} is not editable")
    stored = c.store.get("settings", "runtime") or {}
    merged = {**c.runtime(), **clean}
    if not (merged["chat_enabled"] or merged["call_enabled"]):
        raise HTTPException(422, "keep at least one of chat or call enabled")
    stored.update(clean, updated_at=now_iso())
    await asyncio.to_thread(c.store.put, "settings", "runtime", stored)
    if "retrieval_min_score" in clean:
        c.retrieval.min_score_override = clean["retrieval_min_score"]
    return c.runtime()


# Generic collection routes are registered last so the specific routes above win.
@router.get("/{coll}")
async def list_items(coll: str, c: Container = Depends(get_container)) -> list[dict]:
    _model(coll)
    return sorted(await asyncio.to_thread(c.store.list, coll), key=lambda d: d["id"])


@router.put("/{coll}/{item_id}")
async def upsert(coll: str, item_id: str, body: dict = Body(...),
                 c: Container = Depends(get_container)) -> dict:
    model = _model(coll)
    try:
        doc = model(**{**body, "id": item_id}).to_doc()
    except ValidationError as exc:
        raise HTTPException(422, _first_error(exc)) from exc
    if coll == "inventory":  # editing never silently drops existing reservations
        existing = c.store.get(coll, doc["id"])
        if existing:
            doc["reserved"] = existing["reserved"]
    await asyncio.to_thread(c.store.put, coll, doc["id"], doc)
    return doc


@router.delete("/{coll}/{item_id}")
async def remove(coll: str, item_id: str, c: Container = Depends(get_container)) -> dict:
    _model(coll)
    await asyncio.to_thread(c.store.delete, coll, item_id)
    return {"ok": True}


def _first_error(exc: ValidationError) -> str:
    e = exc.errors()[0]
    return f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}"


def parse_csv_rows(coll: str, text: str) -> tuple[list[dict], list[dict]]:
    """Validate a CSV against the model. Returns (valid docs, errors by row number)."""
    model = _model(coll)
    docs, errors = [], []
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    for line_no, raw in enumerate(reader, start=2):  # header is line 1
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        for key in LIST_FIELDS & row.keys():
            row[key] = [p.strip() for p in row[key].split(";") if p.strip()]
        for key in ("qty", "reserved"):
            if key in row:
                try:
                    row[key] = int(row[key])
                except ValueError:
                    errors.append({"row": line_no, "error": f"{key} must be a whole number"})
                    row = {}
                    break
        if not row:
            continue
        for key in ("on_shift", "active"):
            if key in row:
                row[key] = str(row[key]).lower() in ("1", "true", "yes", "y")
        try:
            docs.append(model(**row).to_doc())
        except ValidationError as exc:
            errors.append({"row": line_no, "error": _first_error(exc)})
    return docs, errors


@router.post("/{coll}/import")
async def import_csv(coll: str, file: UploadFile = File(...),
                     c: Container = Depends(get_container)) -> dict:
    _model(coll)
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "file too large")
    docs, errors = parse_csv_rows(coll, raw.decode("utf-8", errors="replace"))
    for doc in docs:
        if coll == "inventory":
            existing = c.store.get(coll, doc["id"])
            if existing:
                doc["reserved"] = existing["reserved"]
        c.store.put(coll, doc["id"], doc)
    return {"imported": len(docs), "errors": errors}
