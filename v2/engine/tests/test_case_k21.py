"""Tahap 12b — kasus K21 (KEK Gresik) lewat template standar (SPEC §4.11, §11.2).

Angka kunci Excel K21 per mata rantai (`golden/k21_excel.json`, dibuat `tools/extract_k21.py`) vs engine: sama untuk
flow yang tidak terdampak temuan audit; selisih lain dijelaskan A35–A48 (bukan tiruan rumus penuh, keputusan pengguna
2026-11-29). Jalur template: kasus → template → kasus setara secara hasil. Optimizer ≤ rencana kelompok.
"""

import json
import math
import re
from pathlib import Path

import pytest

from tpt_engine.calc import run
from tpt_engine.domain import Case, load_case
from tpt_engine.optimizer.candidates import build_candidates
from tpt_engine.optimizer.milp import MilpOptions, solve
from tpt_engine.optimizer.service import calculate_npv
from tpt_engine.template.workbook import read_template, write_template

V2 = Path(__file__).resolve().parents[2]
GOLD = json.loads((V2 / "engine" / "tests" / "golden" / "k21_excel.json").read_text(encoding="utf-8"))
PK = {"in.fantasi", "out.fantasi", "out.baru"}  # kapal petikemas PK1 (A37)
STATIC_SEA = {"out.jasa", "out.bumi", "out.baru"}  # sea time statis dari pilihan kapal lama (A40)
CLEAN = {"in.jasa", "in.bumi", "in.baru", "in.hasta", "out.hasta"}  # tanpa A37/A40 di rantai pelayaran


@pytest.fixture(scope="module")
def k21() -> Case:
    return load_case(V2 / "cases" / "k21-gresik.json")


@pytest.fixture(scope="module")
def k15() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def res(k21):
    return run.calculate(k21)


def excel(var: str, flow: str) -> list[float]:
    return GOLD["series"][var]["values"][flow]


def test_case_and_source_cells(k21):
    assert k21.meta.id == "k21-gresik"
    assert (len(k21.tenants), len(k21.flows), len(k21.ports), len(k21.ships), len(k21.equipment)) == (5, 10, 10, 20, 6)
    ports = k21.by_id("ports")
    assert ports["yanbu"].refs["jarak_nm"] == "Rute!X4" and ports["mundra"].productivity.equipment_count == 2
    assert ports["tokyo"].max_loa_m is None and ports["bitung"].max_loa_m == 150  # LOA Max 40 m / = dermaga (A45)
    flows = k21.by_id("flows")
    assert flows["in.jasa"].volume.refs["initial"] == "Data Awal!H5"
    assert k21.params.refs["discount_rate"].startswith("Model!AE19") and k21.params.discount_rate == 0.1
    ships = k21.by_id("ships")
    assert ships["ship.sjw_trans"].teu_capacity is None and ships["ship.oocl_australia"].teu_capacity == 4583
    tanker = next(t for t in k21.ship_types if t.code == "tanker")
    assert [p.size for p in tanker.tch_points] == [37000, 50000, 120000, 160000, 320000]
    assert tanker.tch_points[0].refs["usd_per_day"] == "TCH!D80"
    assert k21.plans[0].equipment_by_terminal == {"MP": "eq.hmc_3", "CC": "eq.mla_2"}


def test_template_round_trip(k15, k21):
    """K21 masuk lewat template: export → import (acuan K15) = hasil calculate() identik, tanpa peringatan."""
    data, warnings = write_template(k15, k21)
    assert warnings == []
    c2, w2 = read_template(data, k15)
    assert w2 == []
    ra, rb = run.calculate(k21), run.calculate(c2)
    for var, by in ra.values.items():
        for key, v in by.items():
            assert rb.values[var][key] == pytest.approx(v, rel=1e-12, abs=1e-9), (var, key)
    assert [t.tch_points for t in c2.ship_types] == [[p.model_copy(update={"refs": {}}) for p in t.tch_points]
                                                       for t in k21.ship_types]


def test_demand(res):
    """Proyeksi = Excel (flow TEU dibulatkan ke atas, A12); out.baru: Excel 0,5·D gandum / 15,5 t per TEU (31 kardus dihitung dari volume), engine
    20 kardus 1 m³ muat di kontainer dalam 5,758 × 2,325 × 2,385 m = 10 t per TEU (A46)."""
    for f in GOLD["flows"]:
        en, ex = res.values["cargo.demand_unit"][f], excel("demand", f)
        if f == "out.baru":
            for y in range(20):
                assert en[y] == math.ceil(ex[y] * 15.5 / 10 - 1e-9), y
        elif f in ("in.fantasi", "out.fantasi"):  # TEU dibulatkan ke atas sekali, setelah proyeksi kontinu (A12)
            assert en == [math.ceil(x - 1e-9) for x in ex], f
        else:
            assert en == pytest.approx(ex, rel=1e-12), f


def test_voyage_chain(res):
    v = res.values
    for f in GOLD["flows"]:
        freq, sea, rtd = v["voyage.freq"][f], v["voyage.t_sea"][f], v["voyage.rtd"][f]
        active = [y for y in range(20) if excel("demand", f)[y] > 0]
        if f not in PK:
            assert freq == pytest.approx(excel("frequency", f)), f
        else:  # PK1 2.466 "TEU" (60 % DWT dalam ton) vs 174 TEU → frekuensi ×14 (A37)
            assert all(freq[y] > 10 * excel("frequency", f)[y] for y in active), f
        if f not in STATIC_SEA:
            assert [s * 24 for s in sea] == pytest.approx(excel("sea_time_h", f), rel=1e-9), f
        if f in CLEAN:  # AT+WT+IT 4 jam dihitung di dua pelabuhan di Excel, sekali per call di engine (A39); sisa
            for y in active:  # < 0,2 jam: waktu di pelabuhan asal Excel dari payload, engine dari muatan per call (A40)
                assert excel("rtd_h", f)[y] - rtd[y] * 24 == pytest.approx(4.0, abs=0.2), (f, y)


def test_terminal_and_waterside(res, k21):
    v = res.values
    for f in GOLD["flows"]:
        if f not in PK:  # F · (tPort KEK + 4 jam) — sama persis
            assert v["terminal.ship_days"][f] == pytest.approx(GOLD["series"]["ship_days_kek"]["values"][f], rel=1e-9)
    s = GOLD["scalars"]
    assert v["waterside.depth_req"]["CC"][-1] == pytest.approx(s["depth_req.CC"]["value"])  # 1,2 · T = 13,8 m
    assert v["waterside.depth_req"]["MP"][-1] == pytest.approx(s["depth_req.MP"]["value"])  # 14,4 m
    for t in ("CC", "MP"):  # regresi linier Excel vs interpolasi profil (A44): selisih < 3 %
        assert v["waterside.trestle_len"][t][-1] == pytest.approx(s[f"trestle_len.{t}"]["value"], rel=0.03)
    # alat MP: engine 2 per tambatan dari LOA kapal terpanjang 189,99 m; Excel memakai unit tambatan 200 m → 3 (A48)
    nb, ne = v["terminal.n_berth"]["MP"], v["terminal.n_equip"]["MP"]
    assert ne[-1] == 2 * nb[-1] and GOLD["terminal"]["n_equip.MP"]["values"][-1] == 3 * nb[-1]


def test_plan_and_optimizer(k21, res):
    """Rencana kelompok memuat kapal yang gugur (CK5 draft 12 m di Bungkutoko 10 m); MILP ≤ rencana kelompok."""
    assert res.reasons == {"in.bumi": ["draft 12 m > 10 m di Pelabuhan Bungkutoko"]}
    plan_npv = res.values["obj.npv"]["total"]
    r = solve(build_candidates(k21, "k21-excel"), MilpOptions(mip_gap=0.0, time_limit=60.0))
    assert r.selection is not None and r.evaluation is not None and r.status == "Optimal"
    npv = calculate_npv(k21, "k21-excel", r.selection)
    assert npv == pytest.approx(r.evaluation.npv, rel=1e-9) and npv < plan_npv


def test_audit_ids_documented():
    spec = (V2 / "docs" / "01_SPEC.md").read_text(encoding="utf-8")
    ids = {a for part in ("series", "terminal", "scalars") for x in GOLD[part].values() for a in x["affected_by"]}
    assert ids and all(re.search(rf"^\| {a} \|", spec, re.M) for a in ids), sorted(ids)
