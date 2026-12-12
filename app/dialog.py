"""Dialog helpers: Tanglish reply composition, work-order drafts, corrections.

The state machine itself lives in main.py (diagnose -> draft -> correct ->
confirm -> commit). This module holds the pure, testable pieces: building a
Tanglish reply from a retrieval match, seeding a draft, and applying a spoken
correction like "Illa, medium priority".
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass

from .intent import Intent, extract
from .retrieval import Match


@dataclass
class Draft:
    machine_id: str
    symptom: str
    priority: str = "high"
    technician: str | None = None
    part_sku: str = ""
    part_name: str = ""
    manual_page: int | None = None
    source: str = ""
    fix: str = ""
    version: int = 1

    @property
    def digest(self) -> str:
        """Stable digest of exactly what the operator was asked to confirm."""
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def read_back(self) -> str:
        who = f", assign to {self.technician}" if self.technician else ""
        part = f", reserve {self.part_name}" if self.part_name else ""
        return (f"Work order for {self.machine_id}, {self.symptom}, "
                f"{self.priority} priority{who}{part}. Confirm pannalaama?")

    def to_dict(self) -> dict:
        return asdict(self)


def compose_reply(match: Match, part_stock: int | None, part_name: str) -> str:
    """Build a Tanglish reply that always cites its source."""
    doc = match.doc
    bits: list[str] = []
    if doc.kind == "ticket":
        date = doc.source.split(" ")[2]
        bits.append(f"{date} anniku idhe maadhiri problem vandhadhu — {doc.fix}")
    elif doc.kind == "knowledge":
        bits.append(f"Approved knowledge padi: {doc.fix}")
    elif doc.kind == "chat":
        bits.append(f"Repair chat la sollirukaanga: {doc.fix}")
    elif doc.kind == "maker_manual":
        # No plant fix yet; the maker's manual page is the cited source.
        bits.append(f"Plant la idhukku munnaadi fix illa. {doc.source} padi: {doc.text}")
        return ". ".join(bits) + "."
    else:  # manual
        bits.append(doc.fix)

    if doc.manual_page:
        bits.append(f"Manual page {doc.manual_page} paarunga")
    if part_name and part_stock is not None:
        if part_stock > 0:
            bits.append(f"{part_stock} spare {part_name} stock la irukku")
        else:
            bits.append(f"{part_name} stock la illa, order pannanum")
    bits.append(f"(Source: {doc.source})")
    return ". ".join(bits) + "."


def seed_draft(intent: Intent, match: Match, conn: sqlite3.Connection) -> Draft:
    doc = match.doc
    symptom = ", ".join(intent.symptoms) or "fault reported"
    priority = intent.priority or "high"

    part_sku = doc.part_sku or ""
    part_name = ""
    if part_sku:
        row = conn.execute("SELECT name FROM parts WHERE sku=?", (part_sku,)).fetchone()
        part_name = row["name"] if row else ""

    technician = doc.technician
    if technician:
        # keep only known technicians
        known = conn.execute(
            "SELECT 1 FROM technicians WHERE name=?", (technician,)).fetchone()
        if not known:
            technician = None

    return Draft(
        machine_id=intent.machine_id or (match.doc.machine_id or "UNKNOWN"),
        symptom=symptom, priority=priority, technician=technician,
        part_sku=part_sku, part_name=part_name,
        manual_page=doc.manual_page, source=doc.source, fix=doc.fix,
    )


def apply_correction(draft: Draft, text: str, conn: sqlite3.Connection) -> Draft:
    """Mutate the draft from a spoken correction and return it."""
    intent = extract(text, confidence=1.0)
    if intent.priority:
        draft.priority = intent.priority
    # explicit "high/medium/low priority" phrases
    low = text.lower()
    for level in ("high", "medium", "low"):
        if level in low:
            draft.priority = level
            break
    # reassign technician: "assign to Saravanan" / "Saravanan ku kudunga"
    for tech in conn.execute("SELECT name FROM technicians"):
        if tech["name"].lower() in low:
            draft.technician = tech["name"]
            break
    return draft
