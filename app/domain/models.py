"""Typed records. Stored as plain dicts; timestamps are ISO-8601 UTC strings."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Priority = Literal["low", "medium", "high", "critical"]
SourceType = Literal["manual", "ticket", "chat", "note"]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    def to_doc(self) -> dict:
        return self.model_dump(mode="json")


def slug(value: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in value.lower()).strip("-")


class Machine(Record):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    plant: str = ""
    type: str = ""  # machine family, e.g. "cnc", "hydraulic", "loom"
    aliases: list[str] = Field(default_factory=list)
    active: bool = True

    @field_validator("id")
    @classmethod
    def _slug_id(cls, v: str) -> str:
        return slug(v)


class Technician(Record):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    whatsapp_number: str = ""
    telegram_chat_id: str = ""
    skills: list[str] = Field(default_factory=list)  # machine types, e.g. ["cnc"]
    on_shift: bool = True

    @field_validator("id")
    @classmethod
    def _slug_id(cls, v: str) -> str:
        return slug(v)


class InventoryItem(Record):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    qty: int = Field(ge=0)
    reserved: int = Field(default=0, ge=0)
    machine_compat: list[str] = Field(default_factory=list)  # machine types or ids

    @property
    def remaining(self) -> int:
        return self.qty - self.reserved


class WorkOrder(Record):
    id: str
    machine_id: str
    priority: Priority = "medium"
    assignee: str  # technician id
    description: str = ""
    status: Literal["open", "pending_review", "closed"] = "open"
    created_by_session: str = ""
    idempotency_key: str
    spare_part_id: str = ""
    spare_reserved: bool = False
    technician_notified: bool = False
    est_downtime_min: int | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)


class KnowledgeChunk(Record):
    id: str
    doc_id: str
    text: str
    embedding: list[float]
    source_type: SourceType
    source_ref: str  # human-readable reference, e.g. "CNC-Manual p.41" or "TKT-1042"
    machine_id: str = ""
    machine_type: str = ""
    machine_scope: list[str] = Field(default_factory=list)
    date: str = ""  # YYYY-MM-DD when known
    page: int | None = None
    title: str = ""


class PendingNote(Record):
    id: str
    draft_text: str
    work_order_id: str = ""
    machine_id: str = ""
    session_id: str = ""
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: str = Field(default_factory=now_iso)
    decided_at: str = ""
    decided_by: str = ""


class DocumentRecord(Record):
    id: str
    filename: str
    source_type: SourceType
    machine_type: str = ""
    machine_id: str = ""
    chunks: int = 0
    status: Literal["indexed", "failed", "processing"] = "processing"
    error: str = ""
    blob_ref: str = ""
    uploaded_at: str = Field(default_factory=now_iso)
