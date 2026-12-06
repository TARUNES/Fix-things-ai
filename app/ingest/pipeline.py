"""Parse -> chunk -> embed -> index. Idempotent: re-ingesting a document replaces its chunks."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path

from app.domain.models import DocumentRecord, KnowledgeChunk, SourceType, now_iso, slug
from app.domain.store import Store, batched
from app.ingest.chunking import chunk_text
from app.ingest.parsers import ParseError, parse_chat, parse_pdf, parse_tickets
from app.retrieval.models import Embedder
from app.tools.machines import normalize, resolve_machine


def _chunk_id(doc_id: str, ref: str, idx: int, text: str) -> str:
    return hashlib.sha1(f"{doc_id}|{ref}|{idx}|{text}".encode()).hexdigest()[:24]


def doc_id_for(filename: str, source_type: str) -> str:
    return f"{source_type}-{slug(Path(filename).stem)}"[:80]


def infer_machine(text: str, machines: list[dict]) -> str:
    """Pick the machine whose name/aliases appear most often in a block of text."""
    haystack = normalize(text)
    counts: Counter[str] = Counter()
    for m in machines:
        for alias in {normalize(a) for a in [m["name"], m["id"], *m.get("aliases", [])]}:
            if len(alias) >= 3:
                counts[m["id"]] += haystack.count(alias)
    if not counts:
        return ""
    (mid, n), *rest = counts.most_common(2) + [("", 0)]
    return mid if n > 0 and (not rest or n > rest[0][1]) else ""


def _scope(machine_id: str, machine_type: str) -> list[str]:
    return [s for s in dict.fromkeys([machine_id, machine_type]) if s]


def ingest_document(
    store: Store,
    embedder: Embedder,
    *,
    filename: str,
    data: bytes,
    source_type: SourceType,
    machine_type: str = "",
    machine_id: str = "",
    title: str = "",
    blob_ref: str = "",
) -> DocumentRecord:
    doc_id = doc_id_for(filename, source_type)
    title = title or re.sub(r"[_-]+", " ", Path(filename).stem).strip()
    record = DocumentRecord(id=doc_id, filename=filename, source_type=source_type,
                            machine_type=machine_type, machine_id=machine_id, blob_ref=blob_ref)
    machines = store.list("machines")
    by_id = {m["id"]: m for m in machines}

    try:
        units: list[tuple[str, str, str, int | None, str]] = []  # (ref, text, date, page, machine)
        if source_type == "manual":
            if not (machine_type or machine_id):
                raise ParseError("manuals need a machine type (e.g. 'cnc') so they can be scoped")
            for page in parse_pdf(data):
                for part in chunk_text(page.text):
                    units.append((f"{title} p.{page.number}", part, "", page.number, machine_id))
        elif source_type == "ticket":
            for row in parse_tickets(data, filename):
                mid = ""
                if row.machine:
                    mid = slug(row.machine) if slug(row.machine) in by_id else (
                        resolve_machine(row.machine, machines).to_dict().get("machine_id", ""))
                for part in chunk_text(f"Ticket {row.ticket_id} ({row.date}). {row.text}"):
                    units.append((row.ticket_id, part, row.date, None, mid or machine_id))
        elif source_type == "chat":
            for day in parse_chat(data):
                mid = machine_id or infer_machine(day.text, machines)
                for part in chunk_text(day.text):
                    units.append((f"{title} {day.date}", part, day.date, None, mid))
        else:
            raise ParseError(f"unsupported source type {source_type}")

        texts = [u[1] for u in units]
        vectors = embedder.embed_documents(texts) if texts else []
        new_ids: set[str] = set()
        with batched(store):
            for i, ((ref, text, when, page, mid), vec) in enumerate(
                zip(units, vectors, strict=True)
            ):
                mtype = machine_type or (by_id.get(mid, {}).get("type", ""))
                chunk = KnowledgeChunk(
                    id=_chunk_id(doc_id, ref, i, text), doc_id=doc_id, text=text, embedding=vec,
                    source_type=source_type, source_ref=ref, machine_id=mid, machine_type=mtype,
                    machine_scope=_scope(mid, mtype), date=when, page=page, title=title,
                )
                store.put("knowledge_chunks", chunk.id, chunk.to_doc())
                new_ids.add(chunk.id)
            for old in store.list("knowledge_chunks", where=[("doc_id", "==", doc_id)]):
                if old["id"] not in new_ids:  # document changed: drop stale chunks
                    store.delete("knowledge_chunks", old["id"])
        record.chunks, record.status = len(new_ids), "indexed"
    except ParseError as exc:
        record.status, record.error = "failed", str(exc)
    store.put("documents", doc_id, {**record.to_doc(), "indexed_at": now_iso()})
    return record


# Map a word in a manual's filename to the machine family it covers, so it can be scoped.
# Order matters: the first key found in the filename wins.
_TYPE_HINTS = {
    "fdm": "fdm", "resin": "resin", "sla": "resin", "filament": "dryer", "dryer": "dryer",
    "espresso": "espresso", "oven": "oven", "chiller": "chiller", "cnc": "cnc",
}


def ingest_directory(store: Store, embedder: Embedder, root: Path) -> list[DocumentRecord]:
    """Ingest a corpus folder laid out as manuals/, tickets/, chats/ (see data/corpus)."""
    results: list[DocumentRecord] = []
    for sub, source_type, patterns in (
        ("manuals", "manual", ("*.pdf",)),
        ("tickets", "ticket", ("*.csv", "*.json")),
        ("chats", "chat", ("*.txt",)),
    ):
        for pattern in patterns:
            for path in sorted((root / sub).glob(pattern)):
                low = path.stem.lower()
                mtype = next((v for k, v in _TYPE_HINTS.items() if k in low), "")
                results.append(ingest_document(
                    store, embedder, filename=path.name, data=path.read_bytes(),
                    source_type=source_type, machine_type=mtype if source_type == "manual" else "",
                ))
    mark_index(store, embedder)
    return results


INDEX_META = ("settings", "index")


def mark_index(store: Store, embedder: Embedder) -> None:
    store.put(*INDEX_META, {"embedder": getattr(embedder, "id", embedder.name), "at": now_iso()})


def index_is_current(store: Store, embedder: Embedder) -> bool:
    meta = store.get(*INDEX_META) or {}
    return meta.get("embedder") == getattr(embedder, "id", embedder.name)


def reembed_all(store: Store, embedder: Embedder, batch: int = 100) -> int:
    """Re-embed every chunk with the current model (documents, tickets, chats and notes).

    Chunks keep their text, so nothing needs re-uploading when the embedding model changes.
    """
    chunks = store.list("knowledge_chunks")
    with batched(store):
        for i in range(0, len(chunks), batch):
            part = chunks[i : i + batch]
            vectors = embedder.embed_documents([c["text"] for c in part])
            for chunk, vec in zip(part, vectors, strict=True):
                store.put("knowledge_chunks", chunk["id"], {**chunk, "embedding": vec})
    mark_index(store, embedder)
    return len(chunks)


def delete_document(store: Store, doc_id: str) -> int:
    removed = 0
    for chunk in store.list("knowledge_chunks", where=[("doc_id", "==", doc_id)]):
        store.delete("knowledge_chunks", chunk["id"])
        removed += 1
    store.delete("documents", doc_id)
    return removed


def index_note(store: Store, embedder: Embedder, note: dict, machine: dict | None,
               approved_on: str) -> str:
    """Embed and index an approved supervisor note so future retrievals can cite it."""
    mid = (machine or {}).get("id", note.get("machine_id", ""))
    mtype = (machine or {}).get("type", "")
    text = f"Approved supervisor note ({approved_on}). {note['draft_text']}"
    chunk = KnowledgeChunk(
        id=f"note-{note['id']}", doc_id=f"note-{note['id']}", text=text,
        embedding=embedder.embed_documents([text])[0], source_type="note",
        source_ref=f"NOTE-{note['id']}", machine_id=mid, machine_type=mtype,
        machine_scope=_scope(mid, mtype), date=approved_on, title="Supervisor note",
    )
    store.put("knowledge_chunks", chunk.id, chunk.to_doc())
    return chunk.id
