"""Tahap 11 — laporan & export (SPEC §9.5, layar 0 & 11).

Rangkuman per fase = nilai akhir fase / Σ dalam fase dari `calculate()` (cocok dengan sheet `Rangkuman` K15 untuk
throughput & tambatan); export Excel dibaca ulang = engine (NPV, anuitas, kapal, tambatan; lembar Skenario Evolver /
Optimum v2 / HSD +20 %); jejak CSV satu baris per variabel × kunci × tahun; JSON kasus round trip; import rusak → 422.
"""

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tpt_api.app import app
from tpt_engine.calc import run
from tpt_engine.domain import Case, load_case
from tpt_engine.report.summary import build_summary
from tpt_engine.report.trace import COLUMNS, to_csv, trace_rows
from tpt_engine.report.xlsx import SHEETS, workbook
from tpt_engine.scenario.compare import evaluate_scenarios
from tpt_engine.scenario.sensitivity import sensitivity

V2 = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def case() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def res(case) -> run.CalcResult:
    return run.calculate(case)


def rows_of(s):
    return {(r.var, r.key): r for b in s.blocks for r in b.rows if r.var}


def test_summary_phase_values(case, res):
    """Nilai fase: tahun terakhir fase (keadaan), Σ dalam fase (biaya & investasi, fase 1 termasuk th 0)."""
    s = build_summary(case, res)
    assert [p.name for p in s.phases] == ["pendek", "menengah", "panjang"]
    r = rows_of(s)
    nb = res.values["terminal.n_berth"]["MP"]
    assert r[("terminal.n_berth", "MP")].values == [nb[4], nb[9], nb[19]] == [1, 2, 3]  # Rangkuman!C3:E3
    assert r[("cargo.demand_unit", "in.damai")].values[0] == pytest.approx(3_646_518.75)  # Rangkuman!C5 (GC pendek)
    inv = res.values["invest.total"]["total"]  # indeks 0 = th 0 (invest_start_year)
    row = r[("invest.total", "total")]
    assert row.values[0] == pytest.approx(sum(inv[0:6])) and row.values[2] == pytest.approx(sum(inv[11:21]))
    assert sum(row.values) == pytest.approx(row.total) == pytest.approx(sum(inv))
    assert row.unit == "Rp"
    tc = r[("agg.tc", "total")]
    assert tc.total == pytest.approx(sum(res.values["agg.tc"]["total"]))
    assert r[("obj.npv", "total")].total == pytest.approx(105.179e12, rel=1e-4)
    assert r[("obj.npv", "total")].values == [None, None, None]
    assert r[("shipcost.unit", "out.damai")].unit == "Rp/TEU" and r[("shipcost.unit", "in.damai")].unit == "Rp/t"
    assert s.kpi.npv == r[("obj.npv", "total")].total
    assert {"A7", "A34"} <= {a.id for a in s.audit}  # A34: rpt.summary tidak memakai blok investasi Rangkuman
    ships = next(x for x in s.blocks if x.id == "armada").rows[0]
    assert ships.agg == "text" and ships.values == ["AETOS"] * 3


def test_xlsx_reads_back_engine_values(case, res):
    """Workbook dibaca ulang: kolom Variabel/Kunci menunjuk nilai engine; semua lembar ada."""
    sc = evaluate_scenarios(case)
    sens = sensitivity(case, None, None, ["npv"])
    s = build_summary(case, res, scenarios=sc, sensitivity=sens)
    wb = load_workbook(io.BytesIO(workbook(case, res, s)), read_only=True)
    assert wb.sheetnames == list(SHEETS)
    found = {}
    for row in wb["Rangkuman"].iter_rows(min_row=1, values_only=True):
        if row and len(row) >= 8 and row[6]:
            found[(row[6], row[7])] = row
    npv = found[("obj.npv", "total")]
    assert npv[5] == pytest.approx(res.values["obj.npv"]["total"], rel=1e-12)
    assert found[("agg.annuity", "ton")][5] == pytest.approx(res.values["agg.annuity"]["ton"], rel=1e-12)
    assert found[("voyage.n_ship", "in.damai")][2:5] == tuple(res.values["voyage.n_ship"]["in.damai"][i]
                                                               for i in (4, 9, 19))
    assert found[("terminal.n_berth", "CC")][2:5] == (0, 0, 1)
    # lembar Skenario: kolom kasus aktif + skenario bawaan K15
    sk = list(wb["Skenario"].iter_rows(values_only=True))
    head = next(r for r in sk if r and r[0] == "KPI")
    npvs = next(r for r in sk if r and r[0] == "NPV biaya total")
    by = dict(zip(head[2:], npvs[2:], strict=False))
    vals = {k: v for k, v in by.items() if v is not None}
    assert any(v == pytest.approx(105.179e12, rel=1e-4) for v in vals.values())
    assert any(v == pytest.approx(102.628e12, rel=1e-4) for v in vals.values())
    assert any(v == pytest.approx(113.607e12, rel=1e-4) for v in vals.values())
    assert any(r and r[0] == "Tornado (rencana basis dikunci)" for r in sk)
    # jejak di workbook = CSV
    assert wb["Jejak"].max_row == len(trace_rows(res)) + 1


def test_trace_csv(res):
    rows = trace_rows(res)
    n = sum(len(v) if isinstance(v, list) else 1 for by in res.values.values() for v in by.values())
    assert len(rows) == n
    text = to_csv(rows)
    assert text.startswith("﻿")
    parsed = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    assert tuple(parsed[0]) == COLUMNS and len(parsed) == n
    rtd = next(p for p in parsed if p["var_id"] == "voyage.rtd" and p["key"] == "in.damai" and p["tahun"] == "20")
    assert float(rtd["nilai"]) == res.values["voyage.rtd"]["in.damai"][19]
    assert rtd["satuan"] == "hari" and rtd["section"] == "5.3"
    inv = [p for p in parsed if p["var_id"] == "invest.total"]
    assert inv[0]["tahun"] == str(res.invest_start_year) and inv[0]["satuan"] == "Rp/th"
    npv = next(p for p in parsed if p["var_id"] == "obj.npv")
    assert npv["tahun"] == "" and "A31" in npv["audit"]
    assert next(p for p in parsed if p["var_id"] == "agg.annuity" and p["key"] == "TEU")["satuan"] == "Rp/TEU"


def test_api_export_and_import(case):
    client = TestClient(app)
    body = case.model_dump(mode="json")
    v = client.post("/api/cases/validate", json=body)
    assert v.status_code == 200, v.text
    assert Case.model_validate(v.json()).model_dump() == case.model_dump()  # round trip
    bad = dict(body, params={**body["params"], "bor_max": 1.5}, flows=[{**body["flows"][0], "unit": "kg"}])
    r = client.post("/api/cases/validate", json=bad)
    assert r.status_code == 422
    locs = [tuple(e["loc"]) for e in r.json()["detail"]]
    assert ("params", "bor_max") in locs and ("flows", 0, "unit") in locs
    assert all("msg" in e and "input" not in e for e in r.json()["detail"])
    assert client.post("/api/cases/validate", json={"meta": {}}).status_code == 422

    rep = client.post("/api/report", json={"case": body})
    assert rep.status_code == 200, rep.text
    assert rep.json()["kpi"]["npv"] == pytest.approx(105.179e12, rel=1e-4)
    x = client.post("/api/export/xlsx", json={"case": body, "label": "hsd20"})
    assert x.status_code == 200 and x.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="k15-batam_hsd20_' in x.headers["content-disposition"]
    assert load_workbook(io.BytesIO(x.content), read_only=True).sheetnames == list(SHEETS)
    t = client.post("/api/export/trace", json={"case": body})
    assert t.status_code == 200 and t.headers["content-type"].startswith("text/csv")
    assert t.content.decode("utf-8-sig").startswith(",".join(COLUMNS))
    assert 'filename="k15-batam_kasus_' in t.headers["content-disposition"]
