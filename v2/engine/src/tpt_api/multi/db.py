"""SQLite (modul sqlite3 bawaan) — migrasi berurutan lewat PRAGMA user_version, mode WAL, foreign key aktif.

Tahap 17a: v1 = users, login_codes, sessions, cases, case_versions, case_drafts. Tahap 17b: v2 = results, jobs.
Tahap 17c: v3 = shares, audit_log. Migrasi baru ditambahkan di akhir `MIGRATIONS` tanpa mengubah yang sudah ada.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from .config import settings

MIGRATIONS: list[str] = [
    # v1 — Tahap 17a
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
        created_at TEXT NOT NULL,
        last_login TEXT
    );
    CREATE TABLE login_codes (
        id INTEGER PRIMARY KEY,
        email TEXT NOT NULL,
        code_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        used INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE INDEX login_codes_email ON login_codes (email, created_at);
    CREATE TABLE sessions (
        id INTEGER PRIMARY KEY,
        token_hash TEXT NOT NULL UNIQUE,
        user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE TABLE cases (
        id TEXT PRIMARY KEY,
        owner_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        head_version INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    CREATE INDEX cases_owner ON cases (owner_id, deleted_at);
    CREATE TABLE case_versions (
        id INTEGER PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases (id) ON DELETE CASCADE,
        number INTEGER NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL,
        author_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        UNIQUE (case_id, number)
    );
    CREATE TABLE case_drafts (
        case_id TEXT PRIMARY KEY REFERENCES cases (id) ON DELETE CASCADE,
        data TEXT NOT NULL,
        base_version INTEGER NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # v2 — Tahap 17b: antrean hitung berat & hasil tersimpan
    """
    CREATE TABLE results (
        id INTEGER PRIMARY KEY,
        owner_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        case_id TEXT,
        case_version INTEGER,
        data TEXT NOT NULL,
        seconds REAL NOT NULL DEFAULT 0,
        peak_mb REAL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX results_hash ON results (input_hash);
    CREATE INDEX results_case ON results (case_id, case_version, kind);
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY,
        owner_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        payload TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        cached INTEGER NOT NULL DEFAULT 0,
        case_id TEXT,
        case_version INTEGER,
        result_id INTEGER REFERENCES results (id) ON DELETE SET NULL,
        error TEXT,
        peak_mb REAL,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    );
    CREATE INDEX jobs_status ON jobs (status, created_at);
    CREATE INDEX jobs_owner ON jobs (owner_id, created_at);
    """,
    # v3 — Tahap 17c: berbagi baca-saja & log aktivitas
    """
    CREATE TABLE shares (
        id INTEGER PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases (id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        can_duplicate INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        UNIQUE (case_id, user_id)
    );
    CREATE INDEX shares_user ON shares (user_id);
    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        user_id INTEGER,
        email TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX audit_at ON audit_log (at);
    """,
]

_lock = threading.Lock()
_ready: set[str] = set()


def now() -> datetime:
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def later(**kw: float) -> str:
    return iso(now() + timedelta(**kw))


def migrate(con: sqlite3.Connection) -> int:
    v = con.execute("PRAGMA user_version").fetchone()[0]
    for i, sql in enumerate(MIGRATIONS[v:], start=v + 1):
        con.executescript(f"BEGIN; {sql}; PRAGMA user_version = {i}; COMMIT;")
    return len(MIGRATIONS)


def reset() -> None:
    _ready.clear()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Koneksi per permintaan; transaksi di-commit saat keluar tanpa galat."""
    path = settings().db_path
    key = str(path)
    if key not in _ready:
        with _lock:
            if key not in _ready:
                path.parent.mkdir(parents=True, exist_ok=True)
                c = sqlite3.connect(path)
                c.execute("PRAGMA journal_mode = WAL")
                migrate(c)
                c.close()
                _ready.add(key)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
