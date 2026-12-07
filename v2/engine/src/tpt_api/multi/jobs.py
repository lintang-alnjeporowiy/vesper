"""Antrean hitung berat (Tahap 17b, SPEC §9.6): satu dispatcher (thread) menjalankan job satu per satu di proses anak.

- Proses anak per job (forkserver di Linux, spawn di Windows): batal = proses dihentikan nyata di tahap mana pun;
  melewati batas keras (`time_limit` × 3 + 60 s) = dihentikan dan gagal. Memori puncak proses anak dicatat.
- Kebijakan: maks `MAX_ACTIVE_PER_USER` job antre/berjalan per pengguna, maks `MAX_QUEUE` total, FIFO; job & hasil lebih
  tua dari `RETENTION_DAYS` dibersihkan.
- Hasil tersimpan: kunci = hash (jenis + payload kanonik setelah dijepit); isi sama → hasil langsung (job `cached`).
  Hasil milik pengguna (kunci soal latihan = publik, dipakai semua pengguna); diberi label kasus & versi ruang kerja
  bila dikirim (dimuat otomatis saat membuka versi itu).
"""

from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing as mp
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import audit, db, runners
from .auth import Me, current_user
from .config import settings

log = logging.getLogger("vesper.jobs")
router = APIRouter(prefix="/api/jobs", tags=["jobs"])

Kind = Literal["optimize", "solve", "scenarios", "sensitivity", "exercise_key", "sleep"]
Status = Literal["queued", "running", "done", "failed", "cancelled"]
MAX_ACTIVE_PER_USER = 1
MAX_QUEUE = 20
RETENTION_DAYS = 14
#: hasil dipakai bersama semua pengguna (input dari berkas repo, bukan data pengguna)
PUBLIC_KINDS = {"exercise_key"}
_state: dict[str, Any] = {"cases_dir": Path(".")}


def configure(cases_dir: Path) -> None:
    _state["cases_dir"] = cases_dir


class JobSubmit(BaseModel):
    kind: Kind
    payload: dict[str, Any] = Field(description="isi permintaan endpoint sinkron yang setara (OptimizeRequest, "
                                                "WizardSolve, ScenarioRequest, SensRequest, {case_id, part})")
    case_id: str | None = Field(None, description="kasus ruang kerja (label hasil; hanya milik sendiri)")
    case_version: int | None = Field(None, description="versi kasus yang dihitung (kosong = perubahan belum disimpan)")


class JobOut(BaseModel):
    id: str
    kind: str
    status: Status
    cancel_requested: bool = False
    cached: bool = Field(False, description="hasil diambil dari hitungan sebelumnya dengan isi sama")
    position: int | None = Field(None, description="posisi antrean (1 = berikutnya) saat status queued")
    seconds: float | None = Field(None, description="lama berjalan / total, s")
    error: str | None = None
    peak_mb: float | None = Field(None, description="memori puncak proses anak, MB")
    case_id: str | None = None
    case_version: int | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class JobResult(BaseModel):
    job_id: str | None = None
    kind: str
    case_id: str | None = None
    case_version: int | None = None
    created_at: str
    data: dict[str, Any] = Field(description="hasil berbentuk respons endpoint sinkron yang setara")


def _hash(kind: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256((kind + "\n" + json.dumps(payload, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()


def _secs(a: str | None, b: str | None) -> float | None:
    from datetime import datetime

    if not a:
        return None
    end = datetime.fromisoformat(b) if b else db.now()
    return max(0.0, (end - datetime.fromisoformat(a)).total_seconds())


def _out(con, r) -> JobOut:  # type: ignore[no-untyped-def]
    pos = None
    if r["status"] == "queued":
        pos = con.execute("SELECT COUNT(*) FROM jobs WHERE status = 'queued' AND created_at <= ? AND id != ?",
                          (r["created_at"], r["id"])).fetchone()[0] + 1
    return JobOut(id=r["id"], kind=r["kind"], status=r["status"], cancel_requested=bool(r["cancel_requested"]),
                  cached=bool(r["cached"]), position=pos, seconds=_secs(r["started_at"], r["finished_at"]),
                  error=r["error"], peak_mb=r["peak_mb"], case_id=r["case_id"], case_version=r["case_version"],
                  created_at=r["created_at"], started_at=r["started_at"], finished_at=r["finished_at"])


# ─── dispatcher ─────────────────────────────────────────────────────────────────────────────────
class Dispatcher:
    def __init__(self) -> None:
        self.wake = threading.Event()
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None
        self.proc: Any = None
        self.lock = threading.Lock()

    def ensure(self) -> None:
        with self.lock:
            if self.thread is None or not self.thread.is_alive():
                self.stop_flag.clear()
                self._recover()
                self.thread = threading.Thread(target=self._loop, name="vesper-jobs", daemon=True)
                self.thread.start()
        self.wake.set()

    def stop(self) -> None:
        self.stop_flag.set()
        self.wake.set()
        p = self.proc
        if p is not None and p.is_alive():
            p.terminate()
        if self.thread is not None:
            self.thread.join(timeout=5)
        self.thread = None

    @staticmethod
    def _recover() -> None:
        with db.connect() as con:
            con.execute("UPDATE jobs SET status = 'failed', error = 'server dimulai ulang saat job berjalan', "
                        "finished_at = ? WHERE status = 'running'", (db.iso(db.now()),))
            cut = db.later(days=-RETENTION_DAYS)
            con.execute("DELETE FROM jobs WHERE created_at < ? AND status NOT IN ('queued', 'running')", (cut,))
            con.execute("DELETE FROM results WHERE created_at < ? AND id NOT IN (SELECT result_id FROM jobs "
                        "WHERE result_id IS NOT NULL)", (cut,))
            audit.cleanup(con)

    @staticmethod
    def _ctx():  # type: ignore[no-untyped-def]
        if sys.platform == "win32":
            return mp.get_context("spawn")
        ctx = mp.get_context("forkserver")
        try:
            ctx.set_forkserver_preload(["tpt_api.multi.runners"])
        except Exception:  # noqa: BLE001 — forkserver sudah berjalan
            pass
        return ctx

    def _loop(self) -> None:
        while not self.stop_flag.is_set():
            try:
                job = self._next()
            except Exception as e:  # noqa: BLE001
                log.error("dispatcher: %s", e)
                job = None
            if job is None:
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            self._run(job)

    @staticmethod
    def _next():  # type: ignore[no-untyped-def]
        with db.connect() as con:
            r = con.execute("SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at, rowid LIMIT 1").fetchone()
            if r is None:
                return None
            con.execute("UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?", (db.iso(db.now()), r["id"]))
            return dict(r)

    def _run(self, job: dict[str, Any]) -> None:
        payload = json.loads(job["payload"])
        limit = float(payload.get("time_limit") or (payload.get("options") or {}).get("time_limit") or 60.0)
        hard = limit * 3 + 60.0
        ctx = self._ctx()
        recv, send = ctx.Pipe(duplex=False)
        p = ctx.Process(target=runners.child, args=(job["kind"], payload, str(_state["cases_dir"]), send), daemon=True)
        p.start()
        send.close()
        self.proc = p
        t0 = db.now()
        outcome: tuple[str, str, float | None] | None = None
        status, error = "failed", None
        while True:
            if recv.poll(0.5):
                try:
                    outcome = recv.recv()
                except EOFError:
                    outcome = None
                break
            if not p.is_alive():
                break
            if self.stop_flag.is_set():
                p.terminate()
                error = "server berhenti"
                break
            with db.connect() as con:
                cr = con.execute("SELECT cancel_requested FROM jobs WHERE id = ?", (job["id"],)).fetchone()
            if cr is None or cr[0]:
                p.terminate()
                status, error = "cancelled", "dibatalkan pengguna"
                break
            if (db.now() - t0).total_seconds() > hard:
                p.terminate()
                error = f"melewati batas waktu keras {hard:.0f} s"
                break
        p.join(timeout=5)
        self.proc = None
        peak = outcome[2] if outcome else None
        with db.connect() as con:
            if outcome and outcome[0] == "ok" and status != "cancelled":
                owner = None if job["kind"] in PUBLIC_KINDS else job["owner_id"]
                t = db.iso(db.now())
                rid = con.execute("INSERT INTO results (owner_id, kind, input_hash, case_id, case_version, data, seconds, "
                                  "peak_mb, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                  (owner, job["kind"], job["input_hash"], job["case_id"], job["case_version"],
                                   outcome[1], (db.now() - t0).total_seconds(), peak, t)).lastrowid
                con.execute("UPDATE jobs SET status = 'done', result_id = ?, peak_mb = ?, finished_at = ? WHERE id = ?",
                            (rid, peak, t, job["id"]))
            else:
                if outcome and outcome[0] == "err":
                    error = outcome[1]
                elif error is None:
                    error = f"proses pekerja berhenti tanpa hasil (kode {p.exitcode})"
                con.execute("UPDATE jobs SET status = ?, error = ?, peak_mb = ?, finished_at = ? WHERE id = ?",
                            (status, error, peak, db.iso(db.now()), job["id"]))


DISPATCHER = Dispatcher()


def stop() -> None:
    DISPATCHER.stop()


# ─── API ────────────────────────────────────────────────────────────────────────────────────────
def _own_job(con, job_id: str, user: Me):  # type: ignore[no-untyped-def]
    r = con.execute("SELECT * FROM jobs WHERE id = ? AND owner_id = ?", (job_id, user.id)).fetchone()
    if r is None:
        raise HTTPException(404, "job tidak ditemukan")
    return r


@router.post("", response_model=JobOut, status_code=201)
def submit(req: JobSubmit, user: Me = Depends(current_user)) -> JobOut:  # noqa: B008
    try:
        payload = runners.normalize(req.kind, req.payload)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, f"payload {req.kind} tidak valid: {e}") from e
    h = _hash(req.kind, payload)
    t = db.iso(db.now())
    jid = uuid.uuid4().hex[:16]
    with db.connect() as con:
        if req.case_id is not None and con.execute(
                "SELECT 1 FROM cases WHERE id = ? AND owner_id = ? AND deleted_at IS NULL", (req.case_id, user.id)).fetchone() is None:
            raise HTTPException(404, "kasus tidak ditemukan di ruang kerja Anda")
        hit = con.execute("SELECT id FROM results WHERE input_hash = ? AND (owner_id = ? OR owner_id IS NULL) "
                          "ORDER BY id DESC LIMIT 1", (h, user.id)).fetchone()
        if hit is not None:  # isi sama → hasil langsung
            con.execute("INSERT INTO jobs (id, owner_id, kind, input_hash, payload, status, cached, case_id, case_version, "
                        "result_id, created_at, started_at, finished_at) VALUES (?, ?, ?, ?, ?, 'done', 1, ?, ?, ?, ?, ?, ?)",
                        (jid, user.id, req.kind, h, "{}", req.case_id, req.case_version, hit["id"], t, t, t))
            if req.case_id is not None:  # label versi untuk hasil yang dipakai ulang
                con.execute("UPDATE results SET case_id = COALESCE(case_id, ?), case_version = COALESCE(case_version, ?) "
                            "WHERE id = ? AND owner_id IS NOT NULL", (req.case_id, req.case_version, hit["id"]))
            return _out(con, _own_job(con, jid, user))
        mine = con.execute("SELECT COUNT(*) FROM jobs WHERE owner_id = ? AND status IN ('queued', 'running')",
                           (user.id,)).fetchone()[0]
        if mine >= MAX_ACTIVE_PER_USER:
            raise HTTPException(429, "Anda masih punya hitungan di antrean; tunggu selesai atau batalkan dulu")
        total = con.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')").fetchone()[0]
        if total >= MAX_QUEUE:
            raise HTTPException(503, f"antrean penuh ({MAX_QUEUE} job); coba lagi beberapa menit lagi")
        con.execute("INSERT INTO jobs (id, owner_id, kind, input_hash, payload, status, case_id, case_version, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
                    (jid, user.id, req.kind, h, json.dumps(payload), req.case_id, req.case_version, t))
        audit.log(con, user.id, user.email, "job.kirim", jid, req.kind + (f" {req.case_id} v{req.case_version}" if req.case_id else ""))
        out = _out(con, _own_job(con, jid, user))
    DISPATCHER.ensure()
    return out


@router.get("", response_model=list[JobOut])
def list_jobs(user: Me = Depends(current_user)) -> list[JobOut]:  # noqa: B008
    with db.connect() as con:
        rows = con.execute("SELECT * FROM jobs WHERE owner_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 20",
                           (user.id,)).fetchall()
        return [_out(con, r) for r in rows]


@router.get("/latest", response_model=JobResult | None)
def latest(case_id: str, version: int, kind: Kind, user: Me = Depends(current_user)) -> JobResult | None:  # noqa: B008
    """Hasil terakhir untuk versi kasus ruang kerja (dimuat saat membuka versi itu); None bila belum ada. Penerima
    berbagi (Tahap 17c) melihat hasil milik pemilik kasus."""
    with db.connect() as con:
        c = con.execute("SELECT owner_id FROM cases WHERE id = ? AND deleted_at IS NULL AND (owner_id = ? OR EXISTS "
                        "(SELECT 1 FROM shares s WHERE s.case_id = cases.id AND s.user_id = ?))",
                        (case_id, user.id, user.id)).fetchone()
        if c is None:
            raise HTTPException(404, "kasus tidak ditemukan di ruang kerja Anda")
        r = con.execute("SELECT * FROM results WHERE case_id = ? AND case_version = ? AND kind = ? AND owner_id = ? "
                        "ORDER BY id DESC LIMIT 1", (case_id, version, kind, c["owner_id"])).fetchone()
    if r is None:
        return None
    return JobResult(kind=r["kind"], case_id=r["case_id"], case_version=r["case_version"], created_at=r["created_at"],
                     data=json.loads(r["data"]))


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str, user: Me = Depends(current_user)) -> JobOut:  # noqa: B008
    if settings().multi:
        DISPATCHER.ensure()
    with db.connect() as con:
        return _out(con, _own_job(con, job_id, user))


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel(job_id: str, user: Me = Depends(current_user)) -> JobOut:  # noqa: B008
    with db.connect() as con:
        r = _own_job(con, job_id, user)
        if r["status"] == "queued":
            con.execute("UPDATE jobs SET status = 'cancelled', error = 'dibatalkan pengguna', finished_at = ? WHERE id = ?",
                        (db.iso(db.now()), job_id))
        elif r["status"] == "running":
            con.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (job_id,))
        if r["status"] in ("queued", "running"):
            audit.log(con, user.id, user.email, "job.batal", job_id, r["kind"])
        return _out(con, _own_job(con, job_id, user))


@router.get("/{job_id}/result", response_model=JobResult)
def result(job_id: str, user: Me = Depends(current_user)) -> JobResult:  # noqa: B008
    with db.connect() as con:
        j = _own_job(con, job_id, user)
        if j["status"] != "done" or j["result_id"] is None:
            raise HTTPException(409, f"job belum selesai ({j['status']})")
        r = con.execute("SELECT * FROM results WHERE id = ?", (j["result_id"],)).fetchone()
    if r is None:
        raise HTTPException(410, "hasil sudah dibersihkan; jalankan ulang")
    return JobResult(job_id=job_id, kind=r["kind"], case_id=j["case_id"], case_version=j["case_version"],
                     created_at=r["created_at"], data=json.loads(r["data"]))
