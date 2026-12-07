"""Log aktivitas (Tahap 17c, SPEC §9.6): peristiwa penting + IP, disimpan 90 hari, dilihat admin."""

from __future__ import annotations

import sqlite3

from pydantic import BaseModel

from . import db
from .security import CLIENT_IP

RETENTION_DAYS = 90
#: aksi yang dicatat
ACTIONS = ("daftar", "masuk", "keluar", "kasus.buat", "kasus.hapus", "kasus.ganti_nama", "versi.simpan", "berbagi.tambah",
           "berbagi.cabut", "job.kirim", "job.batal", "admin.ubah_pengguna", "data.ekspor", "akun.hapus")


class AuditRow(BaseModel):
    id: int
    at: str
    user_id: int | None
    email: str
    action: str
    target: str
    detail: str
    ip: str


def log(con: sqlite3.Connection, user_id: int | None, email: str, action: str, target: str = "", detail: str = "") -> None:
    con.execute("INSERT INTO audit_log (at, user_id, email, action, target, detail, ip) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (db.iso(db.now()), user_id, email, action, target, detail[:300], CLIENT_IP.get()))


def cleanup(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM audit_log WHERE at < ?", (db.later(days=-RETENTION_DAYS),))
    con.execute("DELETE FROM sessions WHERE expires_at < ?", (db.iso(db.now()),))
    con.execute("DELETE FROM login_codes WHERE expires_at < ?", (db.later(days=-1),))

