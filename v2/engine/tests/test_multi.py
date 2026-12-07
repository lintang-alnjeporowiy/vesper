"""Tahap 17a — multi-user: kode email, sesi, ruang kerja & versi, otorisasi (SPEC §9.6). Mode lokal tidak berubah."""

import json
import re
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
    monkeypatch.setenv("VESPER_ADMIN_EMAILS", "admin@contoh.id")
    monkeypatch.setenv("VESPER_MAX_USERS", "3")
    config.reset()
    mail.OUTBOX.clear()
    yield
    monkeypatch.delenv("VESPER_MODE")
    config.reset()


def code_for(email: str) -> str:
    to, subject, _ = next(m for m in reversed(mail.OUTBOX) if m[0] == email.lower())
    return re.search(r"\d{6}", subject).group(0)  # type: ignore[union-attr]


def login(email: str, name: str = "") -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/request-code", json={"email": email})
    assert r.status_code == 200, r.text
    v = c.post("/api/auth/verify", json={"email": email, "code": code_for(email), "name": name or None})
    assert v.status_code == 200, v.text
    return c


def test_local_mode_unchanged():
    c = TestClient(app)
    assert c.get("/api/health").json()["mode"] == "local"
    assert c.get("/api/cases").status_code == 200
    assert c.post("/api/auth/request-code", json={"email": "a@b.id"}).status_code == 404
    assert c.get("/api/ws/cases").status_code == 404


def test_login_required_and_flow(multi):
    anon = TestClient(app)
    assert anon.get("/api/health").json()["mode"] == "multi"
    for path in ("/api/cases", "/api/ws/cases", "/api/wizard/schema", "/api/auth/me"):
        assert anon.get(path).status_code == 401, path
    assert anon.post("/api/calculate", json={"case": K15, "modules": ["demand"]}).status_code == 401
    assert anon.post("/api/auth/request-code", json={"email": "bukan-email"}).status_code == 422

    a = login("Ani@Contoh.id", "Ani")
    me = a.get("/api/auth/me").json()
    assert me["email"] == "ani@contoh.id" and me["name"] == "Ani" and me["role"] == "user"
    assert a.post("/api/calculate", json={"case": K15, "modules": ["demand"]}).status_code == 200
    cookie = a.cookies.get("vesper_session")
    assert cookie and "ani" not in cookie
    assert a.post("/api/auth/logout").status_code == 204
    assert a.get("/api/auth/me").status_code == 401


def test_code_rules(multi):
    c = TestClient(app)
    c.post("/api/auth/request-code", json={"email": "budi@contoh.id"})
    good = code_for("budi@contoh.id")
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert c.post("/api/auth/verify", json={"email": "budi@contoh.id", "code": bad}).status_code == 400
    r = c.post("/api/auth/verify", json={"email": "budi@contoh.id", "code": good})
    assert r.status_code == 400 and "percobaan" in r.json()["detail"]  # kode hangus setelah 5 salah
    c.post("/api/auth/request-code", json={"email": "budi@contoh.id"})
    c.post("/api/auth/request-code", json={"email": "budi@contoh.id"})
    assert c.post("/api/auth/request-code", json={"email": "budi@contoh.id"}).status_code == 429
    old = code_for("budi@contoh.id")
    assert c.post("/api/auth/verify", json={"email": "budi@contoh.id", "code": old}).status_code == 200


def test_max_users_and_admin(multi):
    login("u1@contoh.id")
    login("u2@contoh.id")
    login("u3@contoh.id")
    r = TestClient(app).post("/api/auth/request-code", json={"email": "u4@contoh.id"})
    assert r.status_code == 403 and "penuh" in r.json()["detail"]
    admin = login("admin@contoh.id")  # email admin selalu boleh, berperan admin
    assert admin.get("/api/auth/me").json()["role"] == "admin"
    users = admin.get("/api/admin/users").json()
    assert {u["email"] for u in users} >= {"u1@contoh.id", "admin@contoh.id"}
    u1 = login("u1@contoh.id")
    assert u1.get("/api/admin/users").status_code == 403
    uid = next(u["id"] for u in users if u["email"] == "u1@contoh.id")
    assert admin.patch(f"/api/admin/users/{uid}", json={"status": "disabled"}).json()["status"] == "disabled"
    assert u1.get("/api/auth/me").status_code == 401  # sesi dicabut
    assert TestClient(app).post("/api/auth/request-code", json={"email": "u1@contoh.id"}).status_code == 403
    me_id = admin.get("/api/auth/me").json()["id"]
    assert admin.patch(f"/api/admin/users/{me_id}", json={"role": "user"}).status_code == 422


def test_workspace_versions_and_draft(multi):
    a = login("ani@contoh.id")
    dup = a.post("/api/ws/cases/from-example", json={"example_id": "k15-batam"})
    assert dup.status_code == 201
    cid = dup.json()["id"]
    assert dup.json()["head_version"] == 1 and dup.json()["source"] == "contoh:k15-batam"
    assert a.post("/api/ws/cases/from-example", json={"example_id": "../k15-batam"}).status_code == 404
    full = a.get(f"/api/ws/cases/{cid}").json()
    case = full["case"]
    assert case["meta"]["id"] == "k15-batam" and full["draft"] is None

    case["params"]["bor_max"] = 0.65
    s2 = a.post(f"/api/ws/cases/{cid}/versions", json={"case": case, "note": "BOR 65 %", "base_version": 1})
    assert s2.status_code == 201 and s2.json()["head_version"] == 2
    stale = a.post(f"/api/ws/cases/{cid}/versions", json={"case": case, "note": "", "base_version": 1})
    assert stale.status_code == 409
    vs = a.get(f"/api/ws/cases/{cid}/versions").json()
    assert [v["number"] for v in vs] == [2, 1] and vs[0]["note"] == "BOR 65 %"
    assert a.get(f"/api/ws/cases/{cid}/versions/1").json()["params"]["bor_max"] == 0.7
    assert a.get(f"/api/ws/cases/{cid}/versions/9").status_code == 404

    case["params"]["bor_max"] = 0.6
    assert a.put(f"/api/ws/cases/{cid}/draft", json={"case": case, "base_version": 2}).status_code == 204
    f2 = a.get(f"/api/ws/cases/{cid}").json()
    assert f2["has_draft"] and f2["draft"]["params"]["bor_max"] == 0.6 and f2["draft_base"] == 2
    assert f2["case"]["params"]["bor_max"] == 0.65
    assert a.delete(f"/api/ws/cases/{cid}/draft").status_code == 204
    assert a.get(f"/api/ws/cases/{cid}").json()["draft"] is None

    bad = json.loads(json.dumps(case))
    bad["flows"][0]["route_id"] = "tidak-ada"
    assert a.post(f"/api/ws/cases/{cid}/versions", json={"case": bad, "note": "", "base_version": 2}).status_code == 422

    assert a.patch(f"/api/ws/cases/{cid}", json={"name": "Batam revisi"}).json()["name"] == "Batam revisi"
    new = a.post("/api/ws/cases", json={"case": K15, "source": "wizard"})
    assert new.status_code == 201 and new.json()["source"] == "wizard"
    assert len(a.get("/api/ws/cases").json()) == 2
    assert a.delete(f"/api/ws/cases/{cid}").status_code == 204
    assert [c["id"] for c in a.get("/api/ws/cases").json()] == [new.json()["id"]]
    assert a.get(f"/api/ws/cases/{cid}").status_code == 404


def test_users_cannot_touch_each_other(multi):
    a = login("ani@contoh.id")
    b = login("budi@contoh.id")
    cid = a.post("/api/ws/cases/from-example", json={"example_id": "k15-batam"}).json()["id"]
    assert b.get("/api/ws/cases").json() == []
    for method, path, body in (
        ("get", f"/api/ws/cases/{cid}", None),
        ("get", f"/api/ws/cases/{cid}/versions", None),
        ("get", f"/api/ws/cases/{cid}/versions/1", None),
        ("post", f"/api/ws/cases/{cid}/versions", {"case": K15, "note": "", "base_version": 1}),
        ("put", f"/api/ws/cases/{cid}/draft", {"case": K15, "base_version": 1}),
        ("delete", f"/api/ws/cases/{cid}/draft", None),
        ("patch", f"/api/ws/cases/{cid}", {"name": "punyaku"}),
        ("delete", f"/api/ws/cases/{cid}", None),
    ):
        r = getattr(b, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (method, path, r.status_code)
    assert a.get(f"/api/ws/cases/{cid}").json()["name"].endswith("(salinan)")  # tetap utuh
    # kasus contoh hanya baca: tidak ada rute tulis, dan bukan kasus ruang kerja
    assert b.put("/api/cases/k15-batam", json=K15).status_code == 405
    assert b.get("/api/ws/cases/k15-batam").status_code == 404
    assert b.get("/api/cases/k15-batam").status_code == 200
