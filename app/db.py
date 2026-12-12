"""SQLite storage for ShopFloor Voice.

We use the stdlib sqlite3 module (no ORM) to keep the prototype tiny and
dependency-light. The DB is seeded from the JSON fixtures in data/ on first
start. Pass an explicit db_path in tests to get an isolated database.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEFAULT_DB = ROOT / "shopfloor.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS machines (
    id TEXT PRIMARY KEY, type TEXT, name TEXT, line TEXT,
    status TEXT, down_since TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS parts (
    sku TEXT PRIMARY KEY, name TEXT, stock INTEGER, reserved INTEGER, location TEXT,
    plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, machine_id TEXT,
    machine_type TEXT, symptom TEXT, root_cause TEXT, fix TEXT,
    parts_used TEXT, manual_page INTEGER, technician TEXT,
    plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS manual_excerpts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc TEXT, page INTEGER,
    machine_type TEXT, text TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, machine_id TEXT,
    machine_type TEXT, author TEXT, text TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS technicians (
    id TEXT PRIMARY KEY, name TEXT, skills TEXT, whatsapp TEXT,
    plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS work_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, machine_id TEXT,
    symptom TEXT, priority TEXT, technician TEXT, part_sku TEXT,
    manual_page INTEGER, status TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS whatsapp_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, "to" TEXT,
    recipient_name TEXT, body TEXT, mode TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS knowledge (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, machine_id TEXT,
    machine_type TEXT, symptom TEXT, what_worked TEXT, parts_used TEXT,
    author TEXT, approved INTEGER DEFAULT 0, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS escalations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, session_id TEXT,
    machine_id TEXT, reasons TEXT, transcript TEXT, supervisor_message_id INTEGER,
    status TEXT DEFAULT 'open', plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS commits (
    idempotency_key TEXT PRIMARY KEY, session_id TEXT, draft_digest TEXT,
    created_at TEXT, result_json TEXT, plant_id TEXT DEFAULT 'HOSUR'
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY, plant_id TEXT DEFAULT 'HOSUR',
    created_at TEXT, updated_at TEXT, expires_at TEXT,
    draft_json TEXT, intent_json TEXT, gate_json TEXT
);
CREATE TABLE IF NOT EXISTS embeddings (
    cache_key TEXT PRIMARY KEY, plant_id TEXT DEFAULT 'HOSUR', model TEXT,
    text_hash TEXT, vector_json TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ingested_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, plant_id TEXT DEFAULT 'HOSUR',
    filename TEXT, kind TEXT, machine_id TEXT, machine_type TEXT, page INTEGER,
    source TEXT, text TEXT, content_hash TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS knowledge_gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT, plant_id TEXT DEFAULT 'HOSUR',
    created_at TEXT, machine_id TEXT, query TEXT, best_score REAL,
    session_id TEXT, resolved INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS call_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, plant_id TEXT DEFAULT 'HOSUR',
    session_id TEXT, created_at TEXT, event TEXT, machine_id TEXT,
    outcome TEXT, retrieval_status TEXT, latency_ms INTEGER,
    tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0,
    cost_inr REAL, hazard INTEGER DEFAULT 0, transcript TEXT,
    sources_json TEXT, actions_json TEXT, time_to_work_order_s REAL,
    confirmed_via TEXT
);
CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS call_transcripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, plant_id TEXT DEFAULT 'HOSUR',
    session_id TEXT, created_at TEXT, role TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS idx_transcripts_session ON call_transcripts(session_id, id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_gaps_plant ON knowledge_gaps(plant_id, resolved);
CREATE INDEX IF NOT EXISTS idx_events_plant ON call_events(plant_id, created_at);
CREATE INDEX IF NOT EXISTS idx_chunks_plant ON ingested_chunks(plant_id, filename);
"""


DB_LOCK = threading.RLock()


class LockedConnection(sqlite3.Connection):
    """One connection shared by worker threads and the event loop.

    Every statement and commit takes DB_LOCK, the same re-entrant lock that
    callers hold around multi-statement transactions (BEGIN IMMEDIATE ...
    COMMIT). So another thread can never commit half of someone else's
    transaction, and atomic work orders stay atomic.
    """

    def execute(self, *args, **kwargs):  # type: ignore[override]
        with DB_LOCK:
            return super().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):  # type: ignore[override]
        with DB_LOCK:
            return super().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):  # type: ignore[override]
        with DB_LOCK:
            return super().executescript(*args, **kwargs)

    def commit(self):  # type: ignore[override]
        with DB_LOCK:
            return super().commit()

    def rollback(self):  # type: ignore[override]
        with DB_LOCK:
            return super().rollback()


def connect(db_path: str | os.PathLike | None = None) -> sqlite3.Connection:
    path = str(db_path or os.environ.get("SHOPFLOOR_DB") or DEFAULT_DB)
    conn = sqlite3.connect(path, check_same_thread=False, factory=LockedConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _load(name: str) -> list[dict[str, Any]]:
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


# Columns added after v2. Each is added only if missing.
MIGRATIONS: dict[str, dict[str, str]] = {
    "work_orders": {
        "resolved_at": "TEXT", "what_worked": "TEXT", "language": "TEXT",
        "escalated": "INTEGER DEFAULT 0", "source": "TEXT", "session_id": "TEXT",
    },
    "knowledge": {"work_order_id": "INTEGER", "status": "TEXT DEFAULT 'pending'"},
    "call_events": {"language": "TEXT", "channel": "TEXT", "confirmed_via": "TEXT"},
    "escalations": {"acknowledged_at": "TEXT", "severity": "TEXT DEFAULT 'critical'"},
}


def _db_file(conn: sqlite3.Connection) -> Path | None:
    for row in conn.execute("PRAGMA database_list"):
        if row["name"] == "main" and row["file"]:
            return Path(row["file"])
    return None


def _backup(conn: sqlite3.Connection) -> Path | None:
    """Copy the database before altering a schema that already holds data."""
    src = _db_file(conn)
    if not src or not src.exists():
        return None
    has_data = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='work_orders'"
    ).fetchone() and conn.execute("SELECT COUNT(*) c FROM work_orders").fetchone()["c"]
    if not has_data:
        return None
    dest_dir = src.parent / "var" / "backups" if src.parent == ROOT else src.parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{src.stem}-{datetime.now():%Y%m%d-%H%M%S}.db"
    backup = sqlite3.connect(str(dest))
    try:
        conn.backup(backup)
    finally:
        backup.close()
    return dest


def _migrate_columns(conn: sqlite3.Connection) -> list[str]:
    missing: list[tuple[str, str, str]] = []
    for table, columns in MIGRATIONS.items():
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, ddl in columns.items():
            if existing and col not in existing:
                missing.append((table, col, ddl))
    if not missing:
        return []
    _backup(conn)
    for table, col, ddl in missing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.commit()
    return [f"{t}.{c}" for t, c, _ in missing]


def init_db(conn: sqlite3.Connection, *, force: bool = False) -> None:
    """Create schema and seed fixtures if the DB is empty."""
    conn.executescript(SCHEMA)
    conn.commit()
    # Lightweight migrations for databases created by earlier versions.
    for table in ("machines", "parts", "tickets", "manual_excerpts", "chats",
                  "technicians", "work_orders", "whatsapp_log", "knowledge",
                  "escalations", "commits"):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if cols and "plant_id" not in cols:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN plant_id TEXT DEFAULT 'HOSUR'"
            )
    conn.commit()
    _migrate_columns(conn)
    already = conn.execute("SELECT COUNT(*) AS c FROM machines").fetchone()["c"]
    if already and not force:
        return
    if force:
        for t in ("machines", "parts", "tickets", "manual_excerpts", "chats",
                  "technicians", "work_orders", "whatsapp_log", "knowledge",
                  "escalations", "commits", "sessions", "embeddings",
                  "ingested_chunks", "knowledge_gaps", "call_events",
                  "call_transcripts", "app_meta"):
            conn.execute(f"DELETE FROM {t}")

    for m in _load("machines.json"):
        conn.execute(
            "INSERT OR REPLACE INTO machines (id,type,name,line,status,down_since) "
            "VALUES (?,?,?,?,?,?)",
            (m["id"], m["type"], m["name"], m["line"], m["status"], m["down_since"]),
        )
    for p in _load("parts.json"):
        conn.execute(
            "INSERT OR REPLACE INTO parts (sku,name,stock,reserved,location) "
            "VALUES (?,?,?,?,?)",
            (p["sku"], p["name"], p["stock"], p["reserved"], p["location"]),
        )
    for t in _load("tickets.json"):
        conn.execute(
            "INSERT INTO tickets (date,machine_id,machine_type,symptom,root_cause,"
            "fix,parts_used,manual_page,technician) VALUES (?,?,?,?,?,?,?,?,?)",
            (t["date"], t["machine_id"], t["machine_type"], t["symptom"],
             t["root_cause"], t["fix"], t["parts_used"], t["manual_page"], t["technician"]),
        )
    for e in _load("manuals.json"):
        conn.execute(
            "INSERT INTO manual_excerpts (doc,page,machine_type,text) VALUES (?,?,?,?)",
            (e["doc"], e["page"], e["machine_type"], e["text"]),
        )
    for c in _load("chats.json"):
        conn.execute(
            "INSERT INTO chats (date,machine_id,machine_type,author,text) VALUES (?,?,?,?,?)",
            (c["date"], c["machine_id"], c["machine_type"], c["author"], c["text"]),
        )
    for t in _load("technicians.json"):
        conn.execute(
            "INSERT OR REPLACE INTO technicians (id,name,skills,whatsapp) "
            "VALUES (?,?,?,?)",
            (t["id"], t["name"], t["skills"], t["whatsapp"]),
        )
    conn.commit()


def rows_to_dicts(rows) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]

def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default
def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key,value,updated_at) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
