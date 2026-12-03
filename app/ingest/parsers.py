"""Parse manuals (PDF), ticket exports (CSV/JSON) and WhatsApp chat exports (txt)."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date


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


class ParseError(ValueError):
    pass


def parse_pdf(data: bytes) -> list[Page]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [Page(i + 1, (p.extract_text() or "").strip()) for i, p in enumerate(reader.pages)]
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
    out = []
    for i, row in enumerate(rows, start=1):
        row = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items()}
        tid = row.get("ticket_id") or row.get("id") or f"TKT-{i:04d}"
        parts = [f"{f.replace('_', ' ').capitalize()}: {row[f]}" for f in _TICKET_FIELDS if row.get(f)]
        if not parts:
            continue
        machine = row.get("machine_id") or row.get("machine") or ""
        out.append(TicketRow(tid, _norm_date(row.get("date", "")), machine, ". ".join(parts)))
    if not out:
        raise ParseError("no ticket rows found (expected columns like ticket_id,date,machine,symptom,fix)")
    return out


_CHAT_LINE = re.compile(
    r"^\[?(\d{1,2}/\d{1,2}/\d{2,4}),?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APap][Mm])?\]?\s*[-\u2013]?\s*"
    r"([^:]+?):\s*(.*)$"
)


def parse_chat(data: bytes) -> list[ChatDay]:
    """Group a WhatsApp export by day. Multi-line messages stay with their sender."""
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
        raise ParseError("no chat messages found (expected a WhatsApp 'Export chat' .txt file)")
    return [ChatDay(d, "\n".join(msgs)) for d, msgs in sorted(days.items())]
