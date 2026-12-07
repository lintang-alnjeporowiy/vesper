"""Akun sendiri & admin (Tahap 17c, SPEC §9.6): ekspor data milik pengguna, hapus akun, log aktivitas untuk admin."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from . import audit, db
from .auth import COOKIE, Me, admin_router, current_user, require_admin

router = APIRouter(prefix="/api/me", tags=["auth"])


class DeleteAccount(BaseModel):
    confirm_email: str = Field(max_length=254, description="ketik ulang email akun untuk konfirmasi")


@router.get("/export")
def export_data(user: Me = Depends(current_user)) -> Response:  # noqa: B008
    """Arsip JSON semua data milik pengguna: akun, kasus (termasuk yang dihapus lunak) dengan semua versi & draft,
    daftar berbagi, riwayat job (tanpa isi hasil)."""
    with db.connect() as con:
        u = con.execute("SELECT id, email, name, role, created_at, last_login FROM users WHERE id = ?", (user.id,)).fetchone()
        cases = []
        for c in con.execute("SELECT * FROM cases WHERE owner_id = ? ORDER BY created_at", (user.id,)).fetchall():
            versions = [{"number": v["number"], "note": v["note"], "created_at": v["created_at"], "case": json.loads(v["data"])}
                        for v in con.execute("SELECT * FROM case_versions WHERE case_id = ? ORDER BY number", (c["id"],))]
            d = con.execute("SELECT * FROM case_drafts WHERE case_id = ?", (c["id"],)).fetchone()
            shares = [r["email"] for r in con.execute("SELECT u.email FROM shares s JOIN users u ON u.id = s.user_id "
                                                      "WHERE s.case_id = ?", (c["id"],))]
            cases.append({"id": c["id"], "name": c["name"], "source": c["source"], "created_at": c["created_at"],
                          "updated_at": c["updated_at"], "deleted_at": c["deleted_at"], "versions": versions,
                          "draft": json.loads(d["data"]) if d else None, "shared_with": shares})
        jobs = [dict(r) for r in con.execute("SELECT id, kind, status, case_id, case_version, created_at, finished_at, error "
                                             "FROM jobs WHERE owner_id = ? ORDER BY created_at", (user.id,))]
        audit.log(con, user.id, user.email, "data.ekspor", detail=f"{len(cases)} kasus")
    body = json.dumps({"format": "vesper-export-1", "exported_at": db.iso(db.now()), "user": dict(u), "cases": cases,
                       "jobs": jobs}, ensure_ascii=False, indent=1)
    name = f"vesper_data_{user.email.split('@')[0]}_{db.now().date().isoformat()}.json"
    return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("", status_code=204)
def delete_account(req: DeleteAccount, response: Response, user: Me = Depends(current_user)) -> Response:  # noqa: B008
    """Hapus akun sendiri beserta semua kasus, versi, draft, berbagi, job & hasil (permanen). Log aktivitas tetap
    menyimpan email & waktu penghapusan."""
    if req.confirm_email.strip().lower() != user.email:
        raise HTTPException(422, "email konfirmasi tidak cocok")
    with db.connect() as con:
        audit.log(con, user.id, user.email, "akun.hapus")
        con.execute("DELETE FROM users WHERE id = ?", (user.id,))
    response.delete_cookie(COOKIE, path="/")
    response.status_code = 204
    return response


@admin_router.get("/audit", response_model=list[audit.AuditRow])
def list_audit(limit: int = 200, action: str | None = None, _: Me = Depends(require_admin)) -> list[audit.AuditRow]:  # noqa: B008
    limit = max(1, min(limit, 1000))
    with db.connect() as con:
        audit.cleanup(con)
        q = "SELECT * FROM audit_log" + (" WHERE action = ?" if action else "") + " ORDER BY id DESC LIMIT ?"
        rows = con.execute(q, ((action, limit) if action else (limit,))).fetchall()
    return [audit.AuditRow(**dict(r)) for r in rows]
