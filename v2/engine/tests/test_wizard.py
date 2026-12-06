"""Tahap 16a — mode wizard: isian per sheet → buku sel → inti `read_book` (SPEC §4.13).

DoD: jalur wizard = jalur import Excel (Case identik) untuk K15/K21/K24; isian dari nol (tabel inti saja, acuan
untuk sisanya) menjadi kasus; pertanyaan & galat memakai id sel yang bisa dipetakan ke baris wizard; API.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_engine.domain import load_case
from tpt_engine.template.book import Book, col_letter
from tpt_engine.template.wizard import WizardRows, book_from_rows, build, case_rows, rows_from_book, schema
from tpt_engine.template.workbook import FIRST_ROW, FLOW, read_template, write_template

V2 = Path(__file__).resolve().parents[2]
CASES = ("k15-batam", "k21-gresik", "k24-palu")


@pytest.fixture(scope="module")
def base():
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def test_book_basics():
    assert [col_letter(n) for n in (1, 26, 27, 52)] == ["A", "Z", "AA", "AZ"]
    b = Book()
    from tpt_engine.template.book import Sheet

    sh = b.add(Sheet("X", [["a", "b"]]))
    sh.cell(3, 2, 7)
    assert sh["B3"].value == 7 and sh.max_row == 3 and [c.value for c in sh[1]] == ["a", "b"]
    assert list(sh.iter_rows(min_row=3, values_only=True)) == [(None, 7)]
    assert "X" in b and b.sheetnames == ["X"]


@pytest.mark.parametrize("cid", CASES)
def test_wizard_path_equals_excel_path(base, cid):
    """Kasus → template .xlsx → (a) read_template, (b) isian wizard (JSON) → build: Case identik."""
    case = load_case(V2 / "cases" / f"{cid}.json")
    data, _ = write_template(base, case)
    rows = WizardRows.model_validate_json(case_rows(case, base).model_dump_json())
    first = build(rows, base)
    answers = {q.id: "" for q in first.questions}  # pertanyaan disarankan tanpa usulan → dibiarkan kosong
    got = build(rows, base, answers)
    assert got.issues == [] and got.case is not None, got.issues
    want, _ = read_template(data, base, answers)
    assert got.case.model_dump() == want.model_dump()


def test_rows_round_trip(base):
    rows = case_rows(base, base)
    assert rows_from_book(book_from_rows(rows, base)).model_dump() == rows.model_dump()


def _scratch(base) -> WizardRows:
    """Kasus kecil dari nol: satu tenant (jagung karung, GC), satu pelabuhan, dua kapal GC, satu alat MP."""
    k = case_rows(base, base)
    ships = [r for r in k.sheets["Kapal"] if r["id"] in ("ship.aetos", "ship.pacific_spike")]
    eq = [r for r in k.sheets["Alat BM"] if r["id"] == "eq.liebherr_lhm_280"]
    return WizardRows(
        sheets={
            FLOW: [{"tenant.name": "PT Contoh", "commodity.name": "Jagung karung", "commodity.density_t_m3": 0.7,
                    "direction": "inbound", "cargo_form": "GC", "unit": "ton", "port_id": "asal",
                    "volume.start_year": 1, "volume.initial": 500000, "volume.maximum": 900000,
                    "volume.growth_rate": 0.04, "kapal_rencana": "ship.aetos"}],
            "Pelabuhan": [{"id": "asal", "name": "Pelabuhan Asal", "kind": "domestic", "max_draft_m": 12,
                           "longest_berth_m": 250, "productivity.mode": "total", "productivity.value": 400,
                           "productivity.unit": "t/h", "tariff_class": "1", "berth_type": "beton",
                           "jarak_nm": 600}],
            "Kapal": ships, "Alat BM": eq},
        parameters={"meta.id": "contoh", "meta.name": "Kasus contoh wizard", "meta.kek_name": "KEK Contoh",
                    "meta.kek_port_name": "TERSUS Contoh"})


def test_build_from_scratch(base):
    rows = _scratch(base)
    res = build(rows, base)
    assert res.issues == [] and [(q.id, q.level, q.suggested) for q in res.questions] == [
        (f"{FLOW}!id!{FIRST_ROW}", "wajib", "in.pt_contoh")]  # id flow wajib, usulan dari arah + nama tenant
    rows.sheets[FLOW][0]["id"] = res.questions[0].suggested  # wizard mengisi sel seperti diketik
    res2 = build(rows, base)  # alat rencana MP acuan (LHM 280) ada di Alat BM → tidak ditanyakan
    assert res2.case is not None, (res2.issues, res2.questions)
    c = res2.case
    assert c.meta.id == "contoh" and [f.id for f in c.flows] == ["in.pt_contoh"]
    assert c.routes[0].legs[0].distance_nm == 600 and c.plans[0].ship_by_flow == {"in.pt_contoh": "ship.aetos"}
    assert c.kek_site.terminals == base.kek_site.terminals and c.tariffs == base.tariffs  # acuan
    assert c.meta.source_files == []  # berkas sumber acuan tidak ikut
    bad = build(rows.model_copy(update={"advanced": {"meta.source_files": [1]}}), base)
    assert bad.case is None and any(i.sheet == "Parameter lanjutan" for i in bad.issues)  # bukan 500


def test_build_issues_and_questions_map_to_rows(base):
    rows = _scratch(base)
    rows.sheets[FLOW][0].pop("volume.initial")
    rows.sheets["Pelabuhan"][0]["max_draft_m"] = "dalam"
    res = build(rows, base)
    assert res.case is None
    qid = f"{FLOW}!volume.initial!{FIRST_ROW}"
    assert any(i.sheet == "Pelabuhan" and i.row == FIRST_ROW for i in res.issues) or qid in [q.id for q in res.questions]


def test_schema(base):
    s = schema(base, {c: load_case(V2 / "cases" / f"{c}.json") for c in CASES})
    sheets = {x.sheet: x for x in s.sheets}
    assert set(sheets) == {FLOW, "Pelabuhan", "Kapal", "Alat BM", "Fase"}
    port = next(c for c in sheets[FLOW].columns if c.key == "port_id")
    assert port.ref == "Pelabuhan!A" and port.required
    form = next(c for c in sheets[FLOW].columns if c.key == "cargo_form")
    assert form.choices == [f.code for f in base.cargo_forms]
    assert {p.path for p in s.parameters} >= {"meta.name", "horizon.years", "params.discount_rate"}
    assert len(s.ships) >= len(base.ships) and all(it.sources for it in s.ships)
    assert any(len(it.sources) > 1 for it in s.ships + s.equipment) or len(s.ships) == len({i.row["id"] for i in s.ships})


def test_api_wizard(client, base):
    sch = client.get("/api/wizard/schema")
    assert sch.status_code == 200 and sch.json()["base_id"] == base.meta.id
    k21 = json.loads((V2 / "cases" / "k21-gresik.json").read_text(encoding="utf-8"))
    rows = client.post("/api/wizard/rows", json={"case": k21})
    assert rows.status_code == 200 and rows.json()["parameters"]["meta.id"] == "k21-gresik"
    res = client.post("/api/wizard/build", json={"rows": rows.json(), "answers": {}}).json()
    if res["case"] is None:
        res = client.post("/api/wizard/build", json={"rows": rows.json(),
                                                      "answers": {q["id"]: "" for q in res["questions"]}}).json()
    assert res["case"]["meta"]["id"] == "k21-gresik" and res["issues"] == []
    bad = client.post("/api/wizard/build", json={"rows": {"sheets": {}}, "answers": {}}).json()
    assert bad["case"] is None and any(i["msg"] == "sheet inti tidak ada" for i in bad["issues"])


def test_solve_k15(base):
    """Tahap 16b: Solve = rencana isian dihitung + optimasi MILP; rencana optimum jadi plans[0] (SPEC §6.4: K15
    optimum Rp 102,628 T, keruk)."""
    from tpt_engine.calc import run
    from tpt_engine.template.wizard import solve

    r = solve(base)
    assert r.proven and r.case is not None and r.plan is not None and r.kpi is not None and r.kpi_plan is not None
    assert r.kpi.npv == pytest.approx(102.628e12, rel=1e-4) and r.plan.waterside_mode == "dredge"
    assert r.kpi_plan.npv == pytest.approx(run.calculate(base).values["obj.npv"]["total"])
    assert [p.id for p in r.case.plans] == ["k15-excel-optimum", "k15-excel"]
    assert r.case.plans[0].ship_by_flow == r.plan.ship_by_flow and set(r.bor_end) == {"MP", "CC"}


def test_solve_scratch_incomplete_plan(base):
    """Kasus dari nol tanpa kapal rencana: rencana isian belum lengkap (tanpa KPI), optimasi memilih kapal."""
    from tpt_engine.template.wizard import solve

    rows = _scratch(base)
    rows.sheets[FLOW][0]["id"] = "in.pt_contoh"
    b = build(rows, base, {f"{FLOW}!kapal_rencana!{FIRST_ROW}": ""})
    assert b.case is not None, (b.issues, b.questions)
    r = solve(b.case, time_limit=30)
    assert r.kpi_plan is None and "in.pt_contoh" in r.plan_incomplete
    assert not any(x.startswith("plan acuan di luar") for x in r.notes)
    assert r.plan is not None and r.plan.ship_by_flow["in.pt_contoh"] in {"ship.aetos", "ship.pacific_spike"}
    assert r.kpi is not None and r.kpi.npv > 0


def test_api_wizard_solve(client, base):
    k15 = json.loads((V2 / "cases" / "k15-batam.json").read_text(encoding="utf-8"))
    r = client.post("/api/wizard/solve", json={"case": k15, "time_limit": 60})
    assert r.status_code == 200 and r.json()["case"]["plans"][0]["id"] == "k15-excel-optimum"
    assert client.post("/api/wizard/solve", json={"case": k15, "time_limit": 0}).status_code == 422
