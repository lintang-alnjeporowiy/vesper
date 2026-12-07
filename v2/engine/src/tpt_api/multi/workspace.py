"""Ruang kerja: kasus milik pengguna, riwayat versi, draft otomatis, duplikat dari kasus contoh (Tahap 17a, SPEC §9.6).

Engine tetap tanpa state: kasus dikirim utuh ke endpoint hitung seperti biasa; ruang kerja hanya menyimpan JSON kasus
(divalidasi `Case`) per versi. Simpan = versi baru (nomor naik, catatan opsional); draft = satu slot per kasus untuk
perubahan yang belum disimpan (otomatis, tidak membuat versi). Hanya pemilik yang bisa mengubah; Tahap 17c: pemilik
bisa membagikan baca-saja ke email pengguna terdaftar (penerima melihat versi terakhir, riwayat versi, dan hasil
tersimpan, tanpa draft; duplikat bila diizinkan). Kasus tanpa akses dijawab 404 (tidak membocorkan keberadaan). Kasus
contoh (`cases/*.json`) hanya baca: duplikat dulu.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tpt_engine.domain import Case, load_case

from . import audit, db
from .auth import Me, current_user

router = APIRouter(prefix="/api/ws", tags=["workspace"])
_examples: dict[str, Path] = {"dir": Path(".")}
MAX_CASES_PER_USER = 200


def configure(cases_dir: Path) -> None:
    _examples["dir"] = cases_dir


class WsCase(BaseModel):
    id: str
    name: str
    source: str = Field(description="asal: 'contoh:<id>', 'wizard', 'import', 'baru'")
    head_version: int
    created_at: str
    updated_at: str
    has_draft: bool = False
    role: Literal["owner", "viewer"] = Field("owner", description="owner = pemilik; viewer = dibagikan baca-saja")
    owner_name: str = ""
    can_duplicate: bool = Field(True, description="viewer boleh menduplikat ke ruang kerjanya")
    shared_with: int = Field(0, description="jumlah penerima berbagi (pemilik)")


class WsShare(BaseModel):
    user_id: int
    email: str
    name: str
    can_duplicate: bool
    created_at: str


class WsShareAdd(BaseModel):
    email: str = Field(max_length=254)
    can_duplicate: bool = True


class WsCaseFull(WsCase):
    case: Case = Field(description="isi versi terakhir")
    draft: Case | None = Field(None, description="perubahan belum disimpan (bila ada)")
    draft_base: int | None = Field(None, description="versi dasar draft")
    draft_updated_at: str | None = None


class WsVersion(BaseModel):
    number: int
    note: str
    author: str
    created_at: str


class WsCreate(BaseModel):
    case: Case
    name: str | None = Field(None, max_length=120, description="kosong = meta.name kasus")
    source: str = Field("baru", pattern=r"^(wizard|import|baru|contoh:[A-Za-z0-9_-]+)$",
                        description="asal kasus: wizard, import, baru, contoh:<id>")
    note: str = Field("", max_length=300)


class WsFromExample(BaseModel):
    example_id: str = Field(max_length=80)
    name: str | None = Field(None, max_length=120)


class WsSave(BaseModel):
    case: Case
    note: str = Field("", max_length=300)
    base_version: int = Field(description="versi yang diedit; berbeda dari versi terakhir → 409 (tab lain menyimpan)")


class WsDraft(BaseModel):
    case: Case
    base_version: int


class WsPatch(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def _own(con, case_id: str, user: Me):  # type: ignore[no-untyped-def]
    row = con.execute("SELECT * FROM cases WHERE id = ? AND owner_id = ? AND deleted_at IS NULL",
                      (case_id, user.id)).fetchone()
    if row is None:
        raise HTTPException(404, "kasus tidak ditemukan di ruang kerja Anda")
    return row


def _access(con, case_id: str, user: Me) -> tuple:  # type: ignore[no-untyped-def]
    """(baris kasus, peran, boleh duplikat): pemilik, atau penerima berbagi; selain itu 404."""
    row = con.execute("SELECT c.*, u.name AS owner_name FROM cases c JOIN users u ON u.id = c.owner_id "
                      "WHERE c.id = ? AND c.deleted_at IS NULL", (case_id,)).fetchone()
    if row is not None and row["owner_id"] == user.id:
        return row, "owner", True
    if row is not None:
        sh = con.execute("SELECT can_duplicate FROM shares WHERE case_id = ? AND user_id = ?", (case_id, user.id)).fetchone()
        if sh is not None:
            return row, "viewer", bool(sh["can_duplicate"])
    raise HTTPException(404, "kasus tidak ditemukan di ruang kerja Anda")


def _row(r, has_draft: bool = False, role: str = "owner", can_dup: bool = True, shared: int = 0) -> WsCase:  # type: ignore[no-untyped-def]
    keys = r.keys()
    return WsCase(id=r["id"], name=r["name"], source=r["source"], head_version=r["head_version"],
                  created_at=r["created_at"], updated_at=r["updated_at"], has_draft=has_draft, role=role,  # type: ignore[arg-type]
                  owner_name=r["owner_name"] if "owner_name" in keys else "", can_duplicate=can_dup, shared_with=shared)


def _dump(c: Case) -> str:
    return c.model_dump_json(exclude_defaults=False)


def _create(user: Me, case: Case, name: str, source: str, note: str) -> WsCase:
    t = db.iso(db.now())
    cid = uuid.uuid4().hex[:12]
    with db.connect() as con:
        n = con.execute("SELECT COUNT(*) FROM cases WHERE owner_id = ? AND deleted_at IS NULL", (user.id,)).fetchone()[0]
        if n >= MAX_CASES_PER_USER:
            raise HTTPException(403, f"batas {MAX_CASES_PER_USER} kasus per pengguna; hapus kasus lama dulu")
        con.execute("INSERT INTO cases (id, owner_id, name, source, head_version, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 1, ?, ?)", (cid, user.id, name, source, t, t))
        con.execute("INSERT INTO case_versions (case_id, number, note, data, author_id, created_at) "
                    "VALUES (?, 1, ?, ?, ?, ?)", (cid, note, _dump(case), user.id, t))
        audit.log(con, user.id, user.email, "kasus.buat", cid, f"{name} ({source})")
        return _row(_own(con, cid, user))


@router.get("/cases", response_model=list[WsCase])
def list_cases(user: Me = Depends(current_user)) -> list[WsCase]:  # noqa: B008
    with db.connect() as con:
        rows = con.execute("SELECT c.*, EXISTS (SELECT 1 FROM case_drafts d WHERE d.case_id = c.id) AS dr, "
                           "(SELECT COUNT(*) FROM shares s WHERE s.case_id = c.id) AS sh FROM cases c "
                           "WHERE c.owner_id = ? AND c.deleted_at IS NULL ORDER BY c.updated_at DESC",
                           (user.id,)).fetchall()
    return [_row(r, bool(r["dr"]), shared=r["sh"]) for r in rows]


@router.get("/shared", response_model=list[WsCase])
def shared_with_me(user: Me = Depends(current_user)) -> list[WsCase]:  # noqa: B008
    """Kasus yang dibagikan ke saya (baca-saja)."""
    with db.connect() as con:
        rows = con.execute("SELECT c.*, u.name AS owner_name, s.can_duplicate FROM shares s JOIN cases c ON c.id = s.case_id "
                           "JOIN users u ON u.id = c.owner_id WHERE s.user_id = ? AND c.deleted_at IS NULL "
                           "ORDER BY c.updated_at DESC", (user.id,)).fetchall()
    return [_row(r, False, "viewer", bool(r["can_duplicate"])) for r in rows]


@router.post("/cases", response_model=WsCase, status_code=201)
def create_case(req: WsCreate, user: Me = Depends(current_user)) -> WsCase:  # noqa: B008
    return _create(user, req.case, (req.name or req.case.meta.name).strip(), req.source, req.note or "versi awal")


@router.post("/cases/from-example", response_model=WsCase, status_code=201)
def from_example(req: WsFromExample, user: Me = Depends(current_user)) -> WsCase:  # noqa: B008
    p = _examples["dir"] / f"{req.example_id}.json"
    if "/" in req.example_id or "\\" in req.example_id or not p.is_file() or p.name.endswith((".schema.json",
                                                                                                ".soal.json")):
        raise HTTPException(404, f"kasus contoh '{req.example_id}' tidak ditemukan")
    case = load_case(p)
    return _create(user, case, (req.name or f"{case.meta.name} (salinan)").strip(), f"contoh:{req.example_id}",
                   f"duplikat dari kasus contoh {req.example_id}")


@router.get("/cases/{case_id}", response_model=WsCaseFull)
def get_case(case_id: str, user: Me = Depends(current_user)) -> WsCaseFull:  # noqa: B008
    with db.connect() as con:
        r, role, dup = _access(con, case_id, user)
        v = con.execute("SELECT data FROM case_versions WHERE case_id = ? AND number = ?",
                        (case_id, r["head_version"])).fetchone()
        # draft = perubahan pribadi pemilik, tidak terlihat penerima berbagi
        d = con.execute("SELECT * FROM case_drafts WHERE case_id = ?", (case_id,)).fetchone() if role == "owner" else None
        n = con.execute("SELECT COUNT(*) FROM shares WHERE case_id = ?", (case_id,)).fetchone()[0] if role == "owner" else 0
    full = WsCaseFull(**_row(r, d is not None, role, dup, n).model_dump(), case=Case.model_validate_json(v["data"]))
    if d is not None:
        full.draft = Case.model_validate_json(d["data"])
        full.draft_base, full.draft_updated_at = d["base_version"], d["updated_at"]
    return full


@router.patch("/cases/{case_id}", response_model=WsCase)
def rename_case(case_id: str, req: WsPatch, user: Me = Depends(current_user)) -> WsCase:  # noqa: B008
    with db.connect() as con:
        _own(con, case_id, user)
        con.execute("UPDATE cases SET name = ?, updated_at = ? WHERE id = ?", (req.name.strip(), db.iso(db.now()), case_id))
        audit.log(con, user.id, user.email, "kasus.ganti_nama", case_id, req.name.strip())
        return _row(_own(con, case_id, user))


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: str, user: Me = Depends(current_user)) -> None:  # noqa: B008
    """Hapus lunak (versi tetap tersimpan; tidak tampil lagi di ruang kerja)."""
    with db.connect() as con:
        _own(con, case_id, user)
        con.execute("UPDATE cases SET deleted_at = ? WHERE id = ?", (db.iso(db.now()), case_id))
        con.execute("DELETE FROM case_drafts WHERE case_id = ?", (case_id,))
        con.execute("DELETE FROM shares WHERE case_id = ?", (case_id,))
        audit.log(con, user.id, user.email, "kasus.hapus", case_id)


@router.get("/cases/{case_id}/versions", response_model=list[WsVersion])
def list_versions(case_id: str, user: Me = Depends(current_user)) -> list[WsVersion]:  # noqa: B008
    with db.connect() as con:
        _access(con, case_id, user)
        rows = con.execute("SELECT v.number, v.note, v.created_at, COALESCE(u.name, '') AS author FROM case_versions v "
                           "LEFT JOIN users u ON u.id = v.author_id WHERE v.case_id = ? ORDER BY v.number DESC",
                           (case_id,)).fetchall()
    return [WsVersion(number=r["number"], note=r["note"], author=r["author"], created_at=r["created_at"]) for r in rows]


@router.get("/cases/{case_id}/versions/{number}", response_model=Case)
def get_version(case_id: str, number: int, user: Me = Depends(current_user)) -> Case:  # noqa: B008
    with db.connect() as con:
        _access(con, case_id, user)
        v = con.execute("SELECT data FROM case_versions WHERE case_id = ? AND number = ?", (case_id, number)).fetchone()
    if v is None:
        raise HTTPException(404, f"versi {number} tidak ada")
    return Case.model_validate_json(v["data"])


@router.post("/cases/{case_id}/versions", response_model=WsCase, status_code=201)
def save_version(case_id: str, req: WsSave, user: Me = Depends(current_user)) -> WsCase:  # noqa: B008
    with db.connect() as con:
        r = _own(con, case_id, user)
        if req.base_version != r["head_version"]:
            raise HTTPException(409, f"kasus sudah disimpan sebagai versi {r['head_version']} (mis. dari tab lain); "
                                     "muat ulang lalu simpan lagi")
        n = r["head_version"] + 1
        t = db.iso(db.now())
        con.execute("INSERT INTO case_versions (case_id, number, note, data, author_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (case_id, n, req.note.strip(), _dump(req.case), user.id, t))
        con.execute("UPDATE cases SET head_version = ?, updated_at = ? WHERE id = ?", (n, t, case_id))
        con.execute("DELETE FROM case_drafts WHERE case_id = ?", (case_id,))
        audit.log(con, user.id, user.email, "versi.simpan", case_id, f"v{n}" + (f": {req.note.strip()}" if req.note.strip() else ""))
        return _row(_own(con, case_id, user))


@router.put("/cases/{case_id}/draft", status_code=204)
def save_draft(case_id: str, req: WsDraft, user: Me = Depends(current_user)) -> None:  # noqa: B008
    with db.connect() as con:
        _own(con, case_id, user)
        con.execute("INSERT INTO case_drafts (case_id, data, base_version, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (case_id) DO UPDATE SET data = excluded.data, base_version = excluded.base_version, "
                    "updated_at = excluded.updated_at", (case_id, _dump(req.case), req.base_version, db.iso(db.now())))


@router.delete("/cases/{case_id}/draft", status_code=204)
def discard_draft(case_id: str, user: Me = Depends(current_user)) -> None:  # noqa: B008
    with db.connect() as con:
        _own(con, case_id, user)
        con.execute("DELETE FROM case_drafts WHERE case_id = ?", (case_id,))


@router.post("/cases/{case_id}/duplicate", response_model=WsCase, status_code=201)
def duplicate(case_id: str, user: Me = Depends(current_user)) -> WsCase:  # noqa: B008
    """Salin versi terakhir ke ruang kerja sendiri (pemilik, atau penerima berbagi yang diizinkan)."""
    with db.connect() as con:
        r, role, dup = _access(con, case_id, user)
        if role == "viewer" and not dup:
            raise HTTPException(403, "pemilik tidak mengizinkan duplikat kasus ini")
        v = con.execute("SELECT data FROM case_versions WHERE case_id = ? AND number = ?",
                        (case_id, r["head_version"])).fetchone()
    return _create(user, Case.model_validate_json(v["data"]), f"{r['name']} (salinan)", f"salinan:{case_id}",
                   f"salinan v{r['head_version']} dari {r['owner_name'] if role == 'viewer' else 'kasus sendiri'}")


@router.get("/cases/{case_id}/shares", response_model=list[WsShare])
def list_shares(case_id: str, user: Me = Depends(current_user)) -> list[WsShare]:  # noqa: B008
    with db.connect() as con:
        _own(con, case_id, user)
        rows = con.execute("SELECT s.*, u.email, u.name FROM shares s JOIN users u ON u.id = s.user_id WHERE s.case_id = ? "
                           "ORDER BY s.id", (case_id,)).fetchall()
    return [WsShare(user_id=r["user_id"], email=r["email"], name=r["name"], can_duplicate=bool(r["can_duplicate"]),
                    created_at=r["created_at"]) for r in rows]


@router.post("/cases/{case_id}/shares", response_model=list[WsShare], status_code=201)
def add_share(case_id: str, req: WsShareAdd, user: Me = Depends(current_user)) -> list[WsShare]:  # noqa: B008
    email = req.email.strip().lower()
    with db.connect() as con:
        _own(con, case_id, user)
        target = con.execute("SELECT id, status FROM users WHERE email = ?", (email,)).fetchone()
        if target is None or target["status"] != "active":
            raise HTTPException(404, "pengguna dengan email itu belum terdaftar di Vesper (minta ia masuk sekali dulu)")
        if target["id"] == user.id:
            raise HTTPException(422, "tidak perlu membagikan ke diri sendiri")
        con.execute("INSERT INTO shares (case_id, user_id, can_duplicate, created_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (case_id, user_id) DO UPDATE SET can_duplicate = excluded.can_duplicate",
                    (case_id, target["id"], int(req.can_duplicate), db.iso(db.now())))
        audit.log(con, user.id, user.email, "berbagi.tambah", case_id, f"{email}, duplikat={'ya' if req.can_duplicate else 'tidak'}")
    return list_shares(case_id, user)


@router.delete("/cases/{case_id}/shares/{user_id}", status_code=204)
def remove_share(case_id: str, user_id: int, user: Me = Depends(current_user)) -> None:  # noqa: B008
    with db.connect() as con:
        _own(con, case_id, user)
        row = con.execute("SELECT u.email FROM shares s JOIN users u ON u.id = s.user_id WHERE s.case_id = ? AND s.user_id = ?",
                          (case_id, user_id)).fetchone()
        if row is None:
            raise HTTPException(404, "penerima tidak ditemukan")
        con.execute("DELETE FROM shares WHERE case_id = ? AND user_id = ?", (case_id, user_id))
        audit.log(con, user.id, user.email, "berbagi.cabut", case_id, row["email"])
