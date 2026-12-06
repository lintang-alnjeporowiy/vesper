"""Tahap 15a — soal latihan kasus contoh (`cases/<id>.soal.json`, SPEC §4.12): struktur valid terhadap kasus &
registry, kunci jawaban = engine (calculate / optimasi / skenario), API, tanpa data pribadi."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_engine.calc import run
from tpt_engine.domain import load_case
from tpt_engine.exercise import AnswerValue, answer_key, check_exercise, exercise_path, load_exercise
from tpt_engine.optimizer.service import OptimizeOptions, optimize_case

V2 = Path(__file__).resolve().parents[2]
CASES = V2 / "cases"
SOAL = sorted(CASES.glob("*.soal.json"))


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def test_k15_has_exercise():
    assert exercise_path(CASES, "k15-batam") in SOAL


@pytest.mark.parametrize("path", SOAL, ids=lambda p: p.name)
def test_exercise_valid_against_case(path):
    ex = load_exercise(path)
    assert path.name == f"{ex.case_id}.soal.json"
    case = load_case(CASES / f"{ex.case_id}.json")
    assert check_exercise(ex, case) == []
    assert {q.part for q in ex.questions} == {"A", "B"} and set(ex.parts) == {"A", "B"}
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\d{10}", text), "NRP / nomor pribadi tidak boleh ada di soal"


@pytest.mark.parametrize("path", SOAL, ids=lambda p: p.name)
def test_key_part_a_equals_calculate(path):
    ex = load_exercise(path)
    case = load_case(CASES / f"{ex.case_id}.json")
    key = answer_key(ex, case, "A")
    res = run.calculate(case)
    items = {i.id: i for i in key.items}
    for q in ex.questions:
        if q.part != "A":
            continue
        it = items[q.id]
        assert it.error is None, (q.id, it.error)
        assert isinstance(q.answer, AnswerValue)
        v = res.values[q.answer.var][q.answer.key]
        want = v[q.answer.year - (res.invest_start_year if q.answer.var.startswith("invest.") else 1)] \
            if isinstance(v, list) else v
        assert it.value == want, q.id


def test_key_part_b_k15_equals_optimizer():
    ex = load_exercise(exercise_path(CASES, "k15-batam"))
    case = load_case(CASES / "k15-batam.json")
    key = answer_key(ex, case, "B")
    items = {i.id: i for i in key.items}
    assert all(i.error is None for i in key.items), [i.error for i in key.items]
    opt = optimize_case(case, OptimizeOptions(per_mode=False, explain=False))
    assert opt.plan is not None and opt.npv is not None and opt.baseline_npv is not None
    ships = {s.id: s.name for s in case.ships}
    for q in ex.questions:
        a = q.answer
        if q.part != "B" or a.kind != "optimum":
            continue
        it = items[q.id]
        if a.field == "ship":
            assert it.value == ships[opt.plan.ship_by_flow[a.key]]
        elif a.field == "npv":
            assert it.value == pytest.approx(opt.npv)
        elif a.field == "saving":
            assert it.value == pytest.approx(opt.baseline_npv - opt.npv)
    # SPEC §6.4: optimum K15 Rp 102,628 T (keruk) < rencana kelompok
    assert items["B5"].value == pytest.approx(102.628e12, rel=1e-4)
    assert items["B1"].value == "keruk"
    assert items["B8"].value > 0  # HSD +20 % menaikkan NPV


def test_api_exercise(client):
    cases = {c["id"]: c for c in client.get("/api/cases").json()}
    assert cases["k15-batam"]["has_exercise"] is True
    assert not any(i.endswith(".soal") for i in cases)  # berkas soal bukan kasus
    ex = client.get("/api/cases/k15-batam/exercise")
    assert ex.status_code == 200 and ex.json()["case_id"] == "k15-batam"
    assert client.get("/api/cases/tidak-ada/exercise").status_code == 404
    no_soal = [i for i, c in cases.items() if not c["has_exercise"]]
    if no_soal:
        assert client.get(f"/api/cases/{no_soal[0]}/exercise").status_code == 404
    key = client.get("/api/cases/k15-batam/exercise/key", params={"part": "A"})
    assert key.status_code == 200
    body = key.json()
    assert body["part"] == "A" and all(i["error"] is None for i in body["items"])
    assert client.get("/api/cases/k15-batam/exercise/key", params={"part": "C"}).status_code == 422
