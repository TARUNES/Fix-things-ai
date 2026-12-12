"""Bring-your-own plant knowledge: PDF manuals, ticket exports and chats.

Parse -> chunk -> store -> reindex. Uploading the same filename replaces its
old chunks, so a supervisor can correct a manual without duplicating it.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from .intent import extract, normalise_spoken
from .settings import settings


class ParseError(ValueError):
    pass


@dataclass
class Page:
    number: int
    text: str


@dataclass
class TicketRow:
    ticket_id: str
    date: str
    machine: str
    text: str


@dataclass
class ChatDay:
    date: str
    text: str


def parse_pdf(data: bytes) -> list[Page]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [Page(i + 1, (p.extract_text() or "").strip())
                 for i, p in enumerate(reader.pages)]
    except Exception as exc:
        raise ParseError(f"could not read PDF: {exc}") from exc
    pages = [p for p in pages if p.text]
    if not pages:
        raise ParseError("PDF has no extractable text (scanned PDFs need OCR first)")
    return pages


_TICKET_FIELDS = ("symptom", "root_cause", "fix", "parts_used", "notes", "description")


def _norm_date(raw: str) -> str:
    raw = (raw or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", raw)  # dd/mm/yyyy (India)
    if m:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        try:
            return date(y, int(m[2]), int(m[1])).isoformat()
        except ValueError:
            return ""
    return ""


def parse_tickets(data: bytes, filename: str = "") -> list[TicketRow]:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        if filename.lower().endswith(".json") or text.lstrip().startswith(("[", "{")):
            loaded = json.loads(text)
            rows = loaded if isinstance(loaded, list) else loaded.get("tickets", [])
        else:
            rows = list(csv.DictReader(io.StringIO(text)))
    except (json.JSONDecodeError, csv.Error) as exc:
        raise ParseError(f"could not read tickets: {exc}") from exc
    out: list[TicketRow] = []
    for i, row in enumerate(rows, start=1):
        row = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items()}
        tid = row.get("ticket_id") or row.get("id") or f"TKT-{i:04d}"
        parts = [f"{f.replace('_', ' ').capitalize()}: {row[f]}"
                 for f in _TICKET_FIELDS if row.get(f)]
        if not parts:
            continue
        machine = row.get("machine_id") or row.get("machine") or ""
        out.append(TicketRow(tid, _norm_date(row.get("date", "")), machine,
                             ". ".join(parts)))
    if not out:
        raise ParseError("no ticket rows found (expected columns like "
                         "ticket_id,date,machine,symptom,fix)")
    return out


_CHAT_LINE = re.compile(
    r"^\[?(\d{1,2}/\d{1,2}/\d{2,4}),?\s+\d{1,2}:\d{2}(?::\d{2})?"
    r"(?:\s?[APap][Mm])?\]?\s*[-–]?\s*([^:]+?):\s*(.*)$"
)


def parse_chat(data: bytes) -> list[ChatDay]:
    days: dict[str, list[str]] = {}
    current: str | None = None
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        m = _CHAT_LINE.match(line.strip())
        if m:
            current = _norm_date(m[1])
            if not current:
                continue
            if m[3].strip().lower() in {"<media omitted>", "this message was deleted"}:
                continue
            days.setdefault(current, []).append(f"{m[2].strip()}: {m[3].strip()}")
        elif current and line.strip():
            days[current][-1] += " " + line.strip()
    if not days:
        raise ParseError("no chat messages found (expected a WhatsApp export .txt)")
    return [ChatDay(d, "\n".join(msgs)) for d, msgs in sorted(days.items())]


def estimate_tokens(text: str) -> int:
    return int(len(text.split()) * 1.3) + 1


def chunk_text(text: str, max_tokens: int = 450, min_tokens: int = 300) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if estimate_tokens(text) <= max_tokens:
        return [text]
    units = [u.strip() for u in re.split(r"(?<=[.!?])\s+|\n+", text) if u.strip()]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for unit in units:
        tokens = estimate_tokens(unit)
        if tokens > max_tokens:
            if current:
                chunks.append(" ".join(current))
                current, size = [], 0
            words = unit.split()
            step = max(1, int(max_tokens / 1.3))
            chunks += [" ".join(words[i:i + step]) for i in range(0, len(words), step)]
            continue
        if size + tokens > max_tokens and current:
            chunks.append(" ".join(current))
            current, size = [], 0
        current.append(unit)
        size += tokens
    if current:
        tail = " ".join(current)
        if chunks and estimate_tokens(tail) < min_tokens // 2 and (
            estimate_tokens(chunks[-1]) + estimate_tokens(tail) <= int(max_tokens * 1.15)
        ):
            chunks[-1] += " " + tail
        else:
            chunks.append(tail)
    return chunks


def resolve_machine_id(conn: sqlite3.Connection, raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    row = conn.execute("SELECT id FROM machines WHERE id=? OR lower(name)=lower(?)",
                       (raw.upper(), raw)).fetchone()
    if row:
        return row["id"]
    intent = extract(raw, confidence=1.0)
    if intent.machine_id:
        row = conn.execute("SELECT id FROM machines WHERE id=?",
                           (intent.machine_id,)).fetchone()
        if row:
            return row["id"]
    # Match normalized spoken aliases, e.g. "CNC three" against "CNC-3".
    target = normalise_spoken(raw).replace(" ", "")
    for machine in conn.execute("SELECT id, name FROM machines"):
        aliases = {normalise_spoken(machine["id"]).replace(" ", ""),
                   normalise_spoken(machine["name"]).replace(" ", "")}
        if target in aliases:
            return machine["id"]
    return None


def _machine_type(machine_id: str | None) -> str | None:
    return machine_id.split("-")[0] if machine_id else None


def _insert_chunk(conn: sqlite3.Connection, *, filename: str, kind: str,
                  machine_id: str | None, machine_type: str | None,
                  page: int | None, source: str, text: str) -> None:
    conn.execute(
        "INSERT INTO ingested_chunks (plant_id, filename, kind, machine_id, "
        "machine_type, page, source, text, content_hash, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (settings.plant_id, filename, kind, machine_id, machine_type, page,
         source, text, hashlib.sha256(text.encode("utf-8")).hexdigest(),
         datetime.now().isoformat(timespec="seconds")),
    )


def ingest_bytes(conn: sqlite3.Connection, filename: str, data: bytes,
                 *, kind: str = "auto", machine_type: str = "",
                 machine_id: str = "") -> dict:
    """Replace one filename's chunks with freshly parsed content."""
    filename = filename or "upload"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    detected = kind
    if detected == "auto":
        detected = {"pdf": "manual", "csv": "ticket", "json": "ticket",
                    "txt": "chat"}.get(ext, "")
    if not detected:
        raise ParseError("could not detect document type; pass kind=manual|ticket|chat")

    rows: list[dict] = []
    if detected == "manual":
        for page in parse_pdf(data):
            for chunk in chunk_text(page.text):
                rows.append({"kind": "manual", "machine_id": machine_id or None,
                             "machine_type": machine_type or None,
                             "page": page.number, "source": f"{filename} page {page.number}",
                             "text": chunk})
    elif detected == "ticket":
        for ticket in parse_tickets(data, filename):
            resolved = resolve_machine_id(conn, ticket.machine)
            for chunk in chunk_text(ticket.text):
                rows.append({"kind": "ticket", "machine_id": resolved,
                             "machine_type": _machine_type(resolved) or machine_type or None,
                             "page": None,
                             "source": f"{filename} ({ticket.ticket_id or ticket.date})",
                             "text": chunk})
    elif detected == "chat":
        for day in parse_chat(data):
            for chunk in chunk_text(day.text):
                rows.append({"kind": "chat", "machine_id": machine_id or None,
                             "machine_type": machine_type or None, "page": None,
                             "source": f"{filename} {day.date}", "text": chunk})
    else:
        raise ParseError(f"unknown kind: {detected}")

    if not rows:
        raise ParseError("no indexable content found")
    conn.execute("DELETE FROM ingested_chunks WHERE plant_id=? AND filename=?",
                 (settings.plant_id, filename))
    for row in rows:
        _insert_chunk(conn, filename=filename, **row)
    conn.commit()
    return {"filename": filename, "kind": detected, "chunks": len(rows),
            "machine_id": machine_id or None}


def list_documents(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT filename, kind, COUNT(*) AS chunks, MIN(created_at) AS created_at, "
        "MAX(machine_id) AS machine_id FROM ingested_chunks WHERE plant_id=? "
        "GROUP BY filename, kind ORDER BY created_at DESC",
        (settings.plant_id,),
    )
    return [dict(r) for r in rows]


def delete_document(conn: sqlite3.Connection, filename: str) -> int:
    cur = conn.execute(
        "DELETE FROM ingested_chunks WHERE plant_id=? AND filename=?",
        (settings.plant_id, filename),
    )
    conn.commit()
    return cur.rowcount
