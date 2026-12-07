"""Akun lewat kode email (tanpa sandi), sesi cookie, peran admin/pengguna (Tahap 17a, SPEC §9.6).

Alur: `POST /api/auth/request-code` {email} → kode 6 digit dikirim (berlaku `code_minutes`, maks `code_attempts`
percobaan, maks `code_requests_per_window` permintaan per email per jendela) → `POST /api/auth/verify` {email, code,
name?} → akun dibuat bila belum ada (pendaftaran terbuka sampai `max_users`; email di `VESPER_ADMIN_EMAILS` selalu boleh
dan berperan admin) → cookie sesi `vesper_session` (HttpOnly, SameSite=Lax, Secure bila `VESPER_COOKIE_SECURE`).
Kode & token sesi disimpan sebagai hash.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import audit, db, mail
from .config import settings

COOKIE = "vesper_session"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
#: rute yang tetap terbuka di mode multi tanpa sesi
OPEN_PATHS = ("/api/health", "/api/auth/request-code", "/api/auth/verify", "/api/auth/logout", "/api/auth/me")

router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin", tags=["auth"])


class Me(BaseModel):
    id: int
    email: str
    name: str
    role: Literal["admin", "user"]


class CodeRequest(BaseModel):
    email: str = Field(max_length=254)


class CodeRequested(BaseModel):
    sent: bool = True
    minutes: int = Field(description="masa berlaku kode, menit")
    new_account: bool = Field(description="email belum terdaftar: akun dibuat saat kode diverifikasi")


class Verify(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=12)
    name: str | None = Field(None, max_length=80, description="nama tampilan (akun baru)")


class UserRow(Me):
    status: Literal["active", "disabled"]
    created_at: str
    last_login: str | None = None
    cases: int = 0


class UserPatch(BaseModel):
    role: Literal["admin", "user"] | None = None
    status: Literal["active", "disabled"] | None = None


def _norm(email: str) -> str:
    e = email.strip().lower()
    if not EMAIL_RE.match(e):
        raise HTTPException(422, "alamat email tidak valid")
    return e


def _code_hash(email: str, code: str) -> str:
    return hmac.new(settings().secret.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def require_multi() -> None:
    if not settings().multi:
        raise HTTPException(404, "mode lokal: fitur multi-user tidak aktif (VESPER_MODE=multi)")


def _user_of(request: Request) -> Me | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with db.connect() as con:
        row = con.execute(
            "SELECT u.id, u.email, u.name, u.role, u.status, s.id AS sid, s.expires_at FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (_token_hash(token),)).fetchone()
        if row is None or row["expires_at"] < db.iso(db.now()) or row["status"] != "active":
            return None
        con.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (db.iso(db.now()), row["sid"]))
    return Me(id=row["id"], email=row["email"], name=row["name"], role=row["role"])


def current_user(request: Request) -> Me:
    require_multi()
    u = _user_of(request)
    if u is None:
        raise HTTPException(401, "belum masuk")
    return u


def require_admin(u: Me = Depends(current_user)) -> Me:  # noqa: B008
    if u.role != "admin":
        raise HTTPException(403, "khusus admin")
    return u


async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Middleware: di mode multi semua `/api/*` wajib sesi kecuali rute auth & health. Web statis tetap terbuka
    (aplikasi menampilkan layar masuk)."""
    path = request.url.path
    if settings().multi and path.startswith("/api/") and not path.startswith(OPEN_PATHS):
        if _user_of(request) is None:
            return JSONResponse({"detail": "belum masuk"}, status_code=401)
    return await call_next(request)


@router.post("/request-code", response_model=CodeRequested)
def request_code(req: CodeRequest) -> CodeRequested:
    require_multi()
    s = settings()
    email = _norm(req.email)
    with db.connect() as con:
        user = con.execute("SELECT id, status FROM users WHERE email = ?", (email,)).fetchone()
        if user is not None and user["status"] != "active":
            raise HTTPException(403, "akun dinonaktifkan admin")
        if user is None and email not in s.admin_emails:
            n = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if n >= s.max_users:
                raise HTTPException(403, f"pendaftaran penuh (batas {s.max_users} akun); hubungi admin")
        since = db.later(minutes=-s.code_window_minutes)
        recent = con.execute("SELECT COUNT(*) FROM login_codes WHERE email = ? AND created_at > ?",
                             (email, since)).fetchone()[0]
        if recent >= s.code_requests_per_window:
            raise HTTPException(429, f"terlalu banyak permintaan kode; coba lagi dalam {s.code_window_minutes} menit")
        code = f"{secrets.randbelow(10**6):06d}"
        con.execute("UPDATE login_codes SET used = 1 WHERE email = ? AND used = 0", (email,))
        con.execute("INSERT INTO login_codes (email, code_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (email, _code_hash(email, code), db.later(minutes=s.code_minutes), db.iso(db.now())))
    try:
        mail.send_code(email, code, s.code_minutes)
    except mail.MailError as e:
        raise HTTPException(503, str(e)) from e
    return CodeRequested(minutes=s.code_minutes, new_account=user is None)


@router.post("/verify", response_model=Me)
def verify(req: Verify, response: Response) -> Me:
    require_multi()
    s = settings()
    email = _norm(req.email)
    code = re.sub(r"\D", "", req.code)
    with db.connect() as con:
        row = con.execute("SELECT id, code_hash, expires_at, attempts FROM login_codes WHERE email = ? AND used = 0 "
                          "ORDER BY id DESC LIMIT 1", (email,)).fetchone()
        if row is None or row["expires_at"] < db.iso(db.now()):
            raise HTTPException(400, "kode tidak berlaku atau kedaluwarsa; minta kode baru")
        if row["attempts"] >= s.code_attempts:
            con.execute("UPDATE login_codes SET used = 1 WHERE id = ?", (row["id"],))
            con.commit()
            raise HTTPException(400, "terlalu banyak percobaan; minta kode baru")
        if not hmac.compare_digest(row["code_hash"], _code_hash(email, code)):
            con.execute("UPDATE login_codes SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
            con.commit()
            raise HTTPException(400, "kode salah")
        con.execute("UPDATE login_codes SET used = 1 WHERE id = ?", (row["id"],))
        user = con.execute("SELECT id, email, name, role, status FROM users WHERE email = ?", (email,)).fetchone()
        t = db.iso(db.now())
        if user is None:
            n = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if n >= s.max_users and email not in s.admin_emails:
                raise HTTPException(403, f"pendaftaran penuh (batas {s.max_users} akun); hubungi admin")
            role = "admin" if email in s.admin_emails else "user"
            name = (req.name or "").strip() or email.split("@")[0]
            uid = con.execute("INSERT INTO users (email, name, role, created_at, last_login) VALUES (?, ?, ?, ?, ?)",
                              (email, name, role, t, t)).lastrowid
            user = con.execute("SELECT id, email, name, role, status FROM users WHERE id = ?", (uid,)).fetchone()
            audit.log(con, uid, email, "daftar", detail=f"peran {role}")
        else:
            if user["status"] != "active":
                raise HTTPException(403, "akun dinonaktifkan admin")
            role = "admin" if email in s.admin_emails else user["role"]
            con.execute("UPDATE users SET last_login = ?, role = ? WHERE id = ?", (t, role, user["id"]))
            audit.log(con, user["id"], email, "masuk")
        token = secrets.token_urlsafe(32)
        con.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen) VALUES (?, ?, ?, ?, ?)",
                    (_token_hash(token), user["id"], t, db.later(days=s.session_days), t))
    response.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True, samesite="lax",
                        secure=s.cookie_secure, path="/")
    return Me(id=user["id"], email=user["email"], name=user["name"], role=role)  # type: ignore[arg-type]


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    require_multi()
    token = request.cookies.get(COOKIE)
    if token:
        with db.connect() as con:
            row = con.execute("SELECT u.id, u.email FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
                              (_token_hash(token),)).fetchone()
            con.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
            if row is not None:
                audit.log(con, row["id"], row["email"], "keluar")
    response.delete_cookie(COOKIE, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=Me)
def me(u: Me = Depends(current_user)) -> Me:  # noqa: B008
    return u


@admin_router.get("/users", response_model=list[UserRow])
def list_users(_: Me = Depends(require_admin)) -> list[UserRow]:  # noqa: B008
    with db.connect() as con:
        rows = con.execute(
            "SELECT u.*, (SELECT COUNT(*) FROM cases c WHERE c.owner_id = u.id AND c.deleted_at IS NULL) AS n "
            "FROM users u ORDER BY u.id").fetchall()
    return [UserRow(id=r["id"], email=r["email"], name=r["name"], role=r["role"], status=r["status"],
                    created_at=r["created_at"], last_login=r["last_login"], cases=r["n"]) for r in rows]


@admin_router.patch("/users/{user_id}", response_model=UserRow)
def patch_user(user_id: int, req: UserPatch, u: Me = Depends(require_admin)) -> UserRow:  # noqa: B008
    if user_id == u.id and (req.status == "disabled" or req.role == "user"):
        raise HTTPException(422, "admin tidak bisa menonaktifkan / menurunkan dirinya sendiri")
    with db.connect() as con:
        if con.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
            raise HTTPException(404, "pengguna tidak ditemukan")
        if req.role:
            con.execute("UPDATE users SET role = ? WHERE id = ?", (req.role, user_id))
        if req.status:
            con.execute("UPDATE users SET status = ? WHERE id = ?", (req.status, user_id))
            if req.status == "disabled":
                con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        target = con.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()["email"]
        audit.log(con, u.id, u.email, "admin.ubah_pengguna", target,
                  ", ".join(f"{k}={v}" for k, v in (("role", req.role), ("status", req.status)) if v))
    return next(x for x in list_users(u) if x.id == user_id)
