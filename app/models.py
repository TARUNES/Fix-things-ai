"""Pydantic request models for the API."""
from __future__ import annotations

from pydantic import BaseModel, Field


class DiagnoseIn(BaseModel):
    transcript: str = Field(max_length=2000)
    confidence: float = 1.0
    session_id: str | None = None
    machine_id: str | None = None  # set when resolving a disambiguation
    language: str | None = None


class DraftIn(BaseModel):
    session_id: str


class CorrectIn(BaseModel):
    session_id: str
    correction: str = Field(max_length=1000)


class ConfirmIn(BaseModel):
    session_id: str
    # Digest returned by /draft or /correct for the exact read-back shown.
    digest: str | None = None
    # Optional write arguments: if supplied they must match the confirmed draft.
    machine_id: str | None = None
    priority: str | None = None
    part_sku: str | None = None
    via: str = "button"  # button | voice
    operator_words: str = Field(default="", max_length=500)


class KnowledgeIn(BaseModel):
    machine_id: str
    symptom: str
    what_worked: str = Field(max_length=2000)
    parts_used: str = ""
    author: str = "operator"


class ApproveIn(BaseModel):
    knowledge_id: int
    approver: str = "supervisor"


class RejectIn(BaseModel):
    knowledge_id: int
    reason: str = ""


class CloseIn(BaseModel):
    what_worked: str = Field(max_length=2000)
    parts_used: str = ""
    author: str = "operator"


class SessionIn(BaseModel):
    language: str | None = None
    machine_id: str | None = None
    resume_sid: str | None = None
