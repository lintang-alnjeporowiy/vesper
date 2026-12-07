"""Tahap 17c — berbagi baca-saja, log aktivitas, ekspor & hapus akun, keamanan dasar, uji paralel DoD Tahap 17
(SPEC §9.6)."""

import json
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_api.multi import config, mail, security

V2 = Path(__file__).resolve().parents[2]
K15 = json.loads((V2 / "cases" / "k15-batam.json").read_text(encoding="utf-8"))
K24 = json.loads((V2 / "cases" / "k24-palu.json").read_text(encoding="utf-8"))


@pytest.fixture
def multi(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_MODE", "multi")
    monkeypatch.setenv("VESPER_DB", str(tmp_path / "vesper.db"))
    monkeypatch.setenv("VESPER_MAIL_BACKEND", "memory")
    monkeypatch.setenv("VESPER_SECRET", "uji")
    monkeypatch.setenv("VESPER_ADMIN_EMAILS", "admin@contoh.id")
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


def wait(c: TestClient, jid: str, timeout: float = 120) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.3)
    raise AssertionError(j)


def test_share_read_only_and_revoke(multi):
    a, b, c = login("ani@contoh.id"), login("budi@contoh.id"), login("cici@contoh.id")
    cid = a.post("/api/ws/cases/from-example", json={"example_id": "k15-batam"}).json()["id"]
    case = a.get(f"/api/ws/cases/{cid}").json()["case"]
    a.put(f"/api/ws/cases/{cid}/draft", json={"case": case, "base_version": 1})  # draft pribadi pemilik
    assert a.post(f"/api/ws/cases/{cid}/shares", json={"email": "tidak@ada.id"}).status_code == 404
    assert a.post(f"/api/ws/cases/{cid}/shares", json={"email": "ani@contoh.id"}).status_code == 422
    sh = a.post(f"/api/ws/cases/{cid}/shares", json={"email": "Budi@Contoh.id", "can_duplicate": False})
    assert sh.status_code == 201 and [s["email"] for s in sh.json()] == ["budi@contoh.id"]
    assert b.post(f"/api/ws/cases/{cid}/shares", json={"email": "cici@contoh.id"}).status_code == 404  # bukan pemilik

    shared = b.get("/api/ws/shared").json()
    assert [(s["id"], s["role"], s["can_duplicate"], s["owner_name"]) for s in shared] == [(cid, "viewer", False, "ani")]
    full = b.get(f"/api/ws/cases/{cid}").json()
    assert full["role"] == "viewer" and full["draft"] is None and full["case"]["meta"]["id"] == "k15-batam"
    assert b.get(f"/api/ws/cases/{cid}/versions").status_code == 200
    assert b.get(f"/api/ws/cases/{cid}/versions/1").status_code == 200
    for method, path, body in (("post", f"/api/ws/cases/{cid}/versions", {"case": K15, "note": "", "base_version": 1}),
                               ("put", f"/api/ws/cases/{cid}/draft", {"case": K15, "base_version": 1}),
                               ("patch", f"/api/ws/cases/{cid}", {"name": "punyaku"}),
                               ("delete", f"/api/ws/cases/{cid}", None),
                               ("get", f"/api/ws/cases/{cid}/shares", None)):
        r = getattr(b, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, path)  # penerima tidak bisa mengubah apa pun
    assert b.post(f"/api/ws/cases/{cid}/duplicate").status_code == 403  # duplikat tidak diizinkan
    assert c.get(f"/api/ws/cases/{cid}").status_code == 404  # bukan penerima

    a.post(f"/api/ws/cases/{cid}/shares", json={"email": "budi@contoh.id", "can_duplicate": True})
    dup = b.post(f"/api/ws/cases/{cid}/duplicate")
    assert dup.status_code == 201 and dup.json()["source"] == f"salinan:{cid}" and dup.json()["role"] == "owner"

    bid = next(s["user_id"] for s in a.get(f"/api/ws/cases/{cid}/shares").json())
    assert a.delete(f"/api/ws/cases/{cid}/shares/{bid}").status_code == 204
    assert b.get(f"/api/ws/cases/{cid}").status_code == 404  # akses dicabut = hilang
    assert b.get("/api/ws/shared").json() == []
    assert b.get(f"/api/ws/cases/{dup.json()['id']}").status_code == 200  # salinan miliknya tetap


def test_viewer_sees_owner_results(multi):
    a, b = login("ani@contoh.id"), login("budi@contoh.id")
    cid = a.post("/api/ws/cases", json={"case": K24, "source": "baru"}).json()["id"]
    j = a.post("/api/jobs", json={"kind": "optimize", "payload": {"case": K24, "options": {"per_mode": False, "explain": False}},
                                  "case_id": cid, "case_version": 1}).json()
    assert wait(a, j["id"])["status"] == "done"
    params = {"case_id": cid, "version": 1, "kind": "optimize"}
    assert b.get("/api/jobs/latest", params=params).status_code == 404
    a.post(f"/api/ws/cases/{cid}/shares", json={"email": "budi@contoh.id"})
    assert b.get("/api/jobs/latest", params=params).json()["data"]["npv"] > 0
    assert b.get(f"/api/jobs/{j['id']}").status_code == 404  # job tetap pribadi
    # penerima tidak bisa melabeli job dengan kasus orang lain
    assert b.post("/api/jobs", json={"kind": "optimize", "payload": {"case": K24}, "case_id": cid}).status_code == 404


def test_audit_export_delete_account(multi):
    admin = login("admin@contoh.id")
    a = login("ani@contoh.id")
    cid = a.post("/api/ws/cases/from-example", json={"example_id": "k24-palu"}).json()["id"]
    case = a.get(f"/api/ws/cases/{cid}").json()["case"]
    a.post(f"/api/ws/cases/{cid}/versions", json={"case": case, "note": "uji", "base_version": 1})
    a.post(f"/api/ws/cases/{cid}/shares", json={"email": "admin@contoh.id"})
    exp = a.get("/api/me/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    data = exp.json()
    assert data["format"] == "vesper-export-1" and data["user"]["email"] == "ani@contoh.id"
    assert [len(c["versions"]) for c in data["cases"]] == [2] and data["cases"][0]["shared_with"] == ["admin@contoh.id"]

    assert a.get("/api/admin/audit").status_code == 403
    actions = [r["action"] for r in admin.get("/api/admin/audit").json()]
    for act in ("daftar", "kasus.buat", "versi.simpan", "berbagi.tambah", "data.ekspor"):
        assert act in actions, act
    assert all(r["ip"] for r in admin.get("/api/admin/audit").json())

    assert a.request("DELETE", "/api/me", json={"confirm_email": "salah@contoh.id"}).status_code == 422
    assert a.request("DELETE", "/api/me", json={"confirm_email": "ani@contoh.id"}).status_code == 204
    assert a.get("/api/auth/me").status_code == 401
    assert admin.get(f"/api/ws/cases/{cid}").status_code == 404  # kasus ikut terhapus
    assert "ani@contoh.id" not in [u["email"] for u in admin.get("/api/admin/users").json()]
    assert "akun.hapus" in [r["action"] for r in admin.get("/api/admin/audit").json()]


def test_limits_and_headers(multi, monkeypatch):
    c = TestClient(app)
    r = c.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.post("/api/cases/validate", content=b"x" * (5 * 2**20 + 10), headers={"Content-Type": "application/json"}).status_code == 413
    a = login("ani@contoh.id")
    big = {"case": K15, "pad": "x" * (10 * 2**20)}
    assert a.post("/api/ws/cases", json=big).status_code == 413
    monkeypatch.setattr(security, "RATE_AUTH", 3)
    security.WINDOW.clear()
    codes = [c.post("/api/auth/request-code", json={"email": f"u{i}@contoh.id"}).status_code for i in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    r429 = c.post("/api/auth/request-code", json={"email": "x@contoh.id"})
    assert r429.status_code == 429 and int(r429.headers["retry-after"]) > 0


def test_rate_limit_per_session_with_ip_ceiling(multi, monkeypatch):
    """Tahap 18b: pengguna yang sudah masuk punya jatah per sesi (satu kelas di balik satu NAT tidak berbagi satu jatah),
    dibatasi plafon per IP; tanpa sesi tetap per IP."""
    a, b = login("ani@contoh.id"), login("budi@contoh.id")
    monkeypatch.setattr(security, "RATE_GENERAL", 3)
    monkeypatch.setattr(security, "RATE_IP", 8)
    security.WINDOW.clear()
    assert [a.get("/api/ws/cases").status_code for _ in range(4)] == [200, 200, 200, 429]  # jatah sesi a habis (IP: 4)
    assert [b.get("/api/ws/cases").status_code for _ in range(3)] == [200, 200, 200]  # sesi b jatah sendiri (IP: 7)
    anon = TestClient(app)
    assert anon.get("/api/health").status_code == 200  # IP: 8 = plafon
    assert anon.get("/api/health").status_code == 429  # lewat plafon IP
    assert b.get("/api/ws/cases").status_code == 429  # plafon IP berlaku juga untuk sesi
    assert security.session_key({"headers": [(b"cookie", b"x=1; vesper_session=abc")]}) is not None
    assert security.session_key({"headers": [(b"cookie", b"x=1")]}) is None


def test_local_mode_has_headers_but_no_rate_limit():
    c = TestClient(app)
    assert c.get("/api/health").json()["mode"] == "local"
    assert all(c.get("/api/health").status_code == 200 for _ in range(30))
    assert c.get("/api/health").headers["x-frame-options"] == "DENY"
    assert c.post("/api/cases/validate", content=b"x" * (5 * 2**20 + 10), headers={"Content-Type": "application/json"}).status_code == 413


def test_parallel_two_users(multi):
    """DoD Tahap 17: pemilik mengubah, menyimpan & mengoptimasi sementara penerima melihat kasus yang dibagikan dan pengguna
    ketiga juga mengoptimasi — tanpa saling mengganggu; beberapa optimasi bersamaan diproses berurutan."""
    owner, viewer, other = login("ani@contoh.id"), login("budi@contoh.id"), login("cici@contoh.id")
    cid = owner.post("/api/ws/cases", json={"case": K24, "source": "baru"}).json()["id"]
    owner.post(f"/api/ws/cases/{cid}/shares", json={"email": "budi@contoh.id"})
    errors: list[str] = []
    stop = threading.Event()

    def watch() -> None:  # penerima membaca terus selama pemilik bekerja
        seen = 0
        while not stop.is_set():
            r = viewer.get(f"/api/ws/cases/{cid}")
            if r.status_code != 200:
                errors.append(f"viewer {r.status_code}")
            seen = max(seen, r.json()["head_version"])
            if viewer.post("/api/calculate", json={"case": r.json()["case"], "modules": ["demand"]}).status_code != 200:
                errors.append("viewer calculate")
            time.sleep(0.2)
        errors.append(f"seen:{seen}")

    t = threading.Thread(target=watch)
    t.start()
    opts = {"per_mode": False, "explain": False}
    k2 = json.loads(json.dumps(K24))
    k2["params"]["bor_max"] = 0.65
    jo = owner.post("/api/jobs", json={"kind": "optimize", "payload": {"case": K24, "options": opts}, "case_id": cid,
                                       "case_version": 1}).json()
    jc = other.post("/api/jobs", json={"kind": "optimize", "payload": {"case": k2, "options": opts}}).json()
    assert jc["status"] == "queued" and jc["position"] >= 1
    s2 = owner.post(f"/api/ws/cases/{cid}/versions", json={"case": k2, "note": "BOR 65 %", "base_version": 1})
    assert s2.status_code == 201  # pemilik tetap bisa menyimpan saat job berjalan
    done = [wait(owner, jo["id"]), wait(other, jc["id"])]
    stop.set()
    t.join()
    assert [d["status"] for d in done] == ["done", "done"]
    assert done[1]["started_at"] >= done[0]["finished_at"]  # satu pekerja, berurutan
    assert [e for e in errors if not e.startswith("seen:")] == [], errors
    assert errors[-1] == "seen:2"  # penerima melihat versi baru pemilik
    assert viewer.get("/api/jobs/latest", params={"case_id": cid, "version": 1, "kind": "optimize"}).json() is not None


def test_forwarded_for_uses_last_entry(multi, monkeypatch):
    """Tahap 18a: IP dari X-Forwarded-For = entri terakhir (dari proxy tepercaya), bukan entri pertama yang dipalsukan."""
    from tpt_api.multi.security import client_ip

    scope = {"headers": [(b"x-forwarded-for", b"1.2.3.4, 10.0.0.9")], "client": ("127.0.0.1", 5000)}
    assert client_ip(scope) == "127.0.0.1"  # tanpa VESPER_TRUST_PROXY: alamat koneksi
    monkeypatch.setenv("VESPER_TRUST_PROXY", "1")
    config.reset()
    assert client_ip(scope) == "10.0.0.9"


def test_cloudflare_client_ip_header(multi, monkeypatch):
    """Tahap 18a: Cloudflare Tunnel — CF-Connecting-IP dipakai hanya bila koneksi dari cloudflared lokal; batas laju per IP
    asli (pengguna berbeda tidak berbagi satu jatah 127.0.0.1)."""
    from tpt_api.multi.security import client_ip

    monkeypatch.setenv("VESPER_CLIENT_IP_HEADER", "CF-Connecting-IP")
    config.reset()
    h = [(b"cf-connecting-ip", b"203.0.113.7"), (b"x-forwarded-for", b"6.6.6.6")]
    assert client_ip({"headers": h, "client": ("127.0.0.1", 5000)}) == "203.0.113.7"
    assert client_ip({"headers": h, "client": ("198.51.100.2", 5000)}) == "198.51.100.2"  # bukan dari cloudflared lokal
    assert client_ip({"headers": [], "client": ("127.0.0.1", 5000)}) == "127.0.0.1"
    monkeypatch.setattr(security, "RATE_AUTH", 2)
    security.WINDOW.clear()
    c = TestClient(app, client=("127.0.0.1", 50000))

    def req(ip: str, i: int) -> int:
        return c.post("/api/auth/request-code", json={"email": f"x{i}@contoh.id"}, headers={"CF-Connecting-IP": ip}).status_code

    assert [req("203.0.113.7", i) for i in range(3)] == [200, 200, 429]
    assert req("203.0.113.8", 9) == 200  # IP lain punya jatah sendiri
