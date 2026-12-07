"""Tahap 17b — antrean hitung berat: proses anak per job, FIFO, batas per pengguna, batal nyata, otorisasi, hasil
tersimpan per isi & versi (SPEC §9.6). Job `sleep` hanya aktif dengan VESPER_JOB_TEST=1."""

import json
import re
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_api.multi import config, mail

V2 = Path(__file__).resolve().parents[2]
K15 = json.loads((V2 / "cases" / "k15-batam.json").read_text(encoding="utf-8"))


@pytest.fixture
def multi(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_MODE", "multi")
    monkeypatch.setenv("VESPER_DB", str(tmp_path / "vesper.db"))
    monkeypatch.setenv("VESPER_MAIL_BACKEND", "memory")
    monkeypatch.setenv("VESPER_SECRET", "uji")
    monkeypatch.setenv("VESPER_JOB_TEST", "1")
    config.reset()
    mail.OUTBOX.clear()
    yield
    monkeypatch.delenv("VESPER_MODE")
    config.reset()


def login(email: str) -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/request-code", json={"email": email})
    code = re.search(r"\d{6}", next(m for m in reversed(mail.OUTBOX) if m[0] == email)[1]).group(0)  # type: ignore[union-attr]
    assert c.post("/api/auth/verify", json={"email": email, "code": code}).status_code == 200
    return c


def submit(c: TestClient, kind: str, payload: dict, **kw) -> dict:
    r = c.post("/api/jobs", json={"kind": kind, "payload": payload, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def wait(c: TestClient, jid: str, until=("done", "failed", "cancelled"), timeout: float = 90) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in until:
            return j
        time.sleep(0.25)
    raise AssertionError(f"job {jid} tidak mencapai {until}: {j}")


def test_sync_heavy_endpoints_blocked_in_multi(multi):
    a = login("ani@contoh.id")
    for path, body in (("/api/optimize", {"case": K15}), ("/api/wizard/solve", {"case": K15}),
                       ("/api/scenarios", {"case": K15}), ("/api/sensitivity", {"case": K15})):
        r = a.post(path, json=body)
        assert r.status_code == 409 and "/api/jobs" in r.json()["detail"], path
    assert a.get("/api/cases/k15-batam/exercise/key", params={"part": "B"}).status_code == 409
    assert a.get("/api/cases/k15-batam/exercise/key", params={"part": "A"}).status_code == 200  # ringan
    assert a.post("/api/jobs", json={"kind": "optimize", "payload": {"case": {"x": 1}}}).status_code == 422


def test_fifo_one_at_a_time_and_user_limit(multi):
    a, b, c = login("a@contoh.id"), login("b@contoh.id"), login("c@contoh.id")
    ja = submit(a, "sleep", {"seconds": 1.5})
    assert a.post("/api/jobs", json={"kind": "sleep", "payload": {"seconds": 1}}).status_code == 429  # 1 aktif/pengguna
    jb = submit(b, "sleep", {"seconds": 1.5})
    jc = submit(c, "sleep", {"seconds": 1.5})
    assert jc["status"] == "queued" and jc["position"] >= 2
    done = [wait(x, j["id"]) for x, j in ((a, ja), (b, jb), (c, jc))]
    assert [d["status"] for d in done] == ["done"] * 3
    times = [(datetime.fromisoformat(d["started_at"]), datetime.fromisoformat(d["finished_at"])) for d in done]
    for (_, end), (start, _) in zip(times, times[1:]):
        assert start >= end  # satu pekerja: job berikutnya mulai setelah yang sebelumnya selesai (FIFO)
    assert all(d["peak_mb"] for d in done)
    r = a.get(f"/api/jobs/{ja['id']}/result").json()
    assert r["data"] == {"slept": 1.5}


def test_cancel_running_and_queued(multi):
    a, b = login("a@contoh.id"), login("b@contoh.id")
    ja = submit(a, "sleep", {"seconds": 60})
    wait(a, ja["id"], until=("running",))
    jb = submit(b, "sleep", {"seconds": 60})
    assert b.post(f"/api/jobs/{jb['id']}/cancel").json()["status"] == "cancelled"  # yang antre: langsung
    t0 = time.time()
    assert a.post(f"/api/jobs/{ja['id']}/cancel").json()["cancel_requested"]
    j = wait(a, ja["id"], timeout=20)
    assert j["status"] == "cancelled" and time.time() - t0 < 10  # proses anak dihentikan nyata
    assert a.get(f"/api/jobs/{ja['id']}/result").status_code == 409
    jf = submit(a, "sleep", {"seconds": 0.1, "fail": True})
    f = wait(a, jf["id"])
    assert f["status"] == "failed" and "job uji gagal" in f["error"]


def test_jobs_are_private(multi):
    a, b = login("a@contoh.id"), login("b@contoh.id")
    cid = a.post("/api/ws/cases/from-example", json={"example_id": "k15-batam"}).json()["id"]
    ja = submit(a, "sleep", {"seconds": 0.2}, case_id=cid, case_version=1)
    wait(a, ja["id"])
    assert b.get(f"/api/jobs/{ja['id']}").status_code == 404
    assert b.get(f"/api/jobs/{ja['id']}/result").status_code == 404
    assert b.post(f"/api/jobs/{ja['id']}/cancel").status_code == 404
    assert b.get("/api/jobs").json() == []
    assert b.get("/api/jobs/latest", params={"case_id": cid, "version": 1, "kind": "sleep"}).status_code == 404
    assert b.post("/api/jobs", json={"kind": "sleep", "payload": {"seconds": 0.1}, "case_id": cid}).status_code == 404


def test_results_reused_per_content_and_version(multi):
    a, b = login("a@contoh.id"), login("b@contoh.id")
    cid = a.post("/api/ws/cases/from-example", json={"example_id": "k15-batam"}).json()["id"]
    opts = {"per_mode": False, "explain": False, "time_limit": 500}  # dijepit ke 120 s
    j1 = submit(a, "optimize", {"case": K15, "options": opts}, case_id=cid, case_version=1)
    d1 = wait(a, j1["id"], timeout=180)
    assert d1["status"] == "done" and not d1["cached"] and d1["peak_mb"] > 50
    npv = a.get(f"/api/jobs/{j1['id']}/result").json()["data"]["npv"]
    assert npv == pytest.approx(102.628e12, rel=1e-4)
    j2 = submit(a, "optimize", {"case": K15, "options": opts}, case_id=cid, case_version=1)
    assert j2["status"] == "done" and j2["cached"]  # isi sama → langsung
    lat = a.get("/api/jobs/latest", params={"case_id": cid, "version": 1, "kind": "optimize"}).json()
    assert lat["data"]["npv"] == npv
    assert a.get("/api/jobs/latest", params={"case_id": cid, "version": 2, "kind": "optimize"}).json() is None
    changed = json.loads(json.dumps(K15))
    changed["params"]["bor_max"] = 0.65
    j3 = submit(a, "optimize", {"case": changed, "options": opts})
    assert j3["status"] == "queued" and not j3["cached"]  # isi berubah → hitung baru
    a.post(f"/api/jobs/{j3['id']}/cancel")
    wait(a, j3["id"])
    jb = submit(b, "optimize", {"case": K15, "options": opts})
    assert not jb["cached"]  # hasil milik pengguna lain tidak dipakai
    b.post(f"/api/jobs/{jb['id']}/cancel")
    wait(b, jb["id"])
    # kunci soal latihan = publik: dipakai bersama
    ka = submit(a, "exercise_key", {"case_id": "k15-batam", "part": "A"})
    assert wait(a, ka["id"])["status"] == "done"
    kb = submit(b, "exercise_key", {"case_id": "k15-batam", "part": "A"})
    assert kb["cached"] and b.get(f"/api/jobs/{kb['id']}/result").json()["data"]["part"] == "A"


def test_worker_context_and_memory_probe():
    """Tahap 18a: Linux memakai forkserver (preload runners), Windows spawn; pengukur memori puncak berfungsi."""
    import sys

    from tpt_api.multi import jobs, runners

    ctx = jobs.Dispatcher._ctx()
    assert ctx.get_start_method() == ("spawn" if sys.platform == "win32" else "forkserver")
    peak = runners.peak_mb()
    assert peak is not None and 5 < peak < 4000


def test_docs_can_be_disabled():
    import subprocess
    import sys

    code = ("import os; os.environ['VESPER_DOCS']='0'; from fastapi.testclient import TestClient; "
            "from tpt_api.app import app; c=TestClient(app); "
            "print(c.get('/docs').status_code, c.get('/openapi.json').status_code, c.get('/api/health').status_code)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
    assert out == ["404", "404", "200"]
