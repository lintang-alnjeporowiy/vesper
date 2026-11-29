"""Tahap 12c — kasus K24 (KEK Palu) lewat template standar (SPEC §4.11, §11.3).

Angka kunci Excel K24 per mata rantai (`golden/k24_excel.json`, dibuat `tools/extract_k24.py`, sheet `Model Hitung
Baru`) vs engine: sama untuk flow yang tidak terdampak temuan audit; selisih lain dijelaskan A49–A66. Jalur template:
kasus → template → kasus setara secara hasil. Optimizer ≤ rencana kelompok.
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
GOLD = json.loads((V2 / "engine" / "tests" / "golden" / "k24_excel.json").read_text(encoding="utf-8"))
PK = {"in.gajah", "out.gajah", "out.gerai"}
#: payload v2 = Excel (A50/A51 tidak berlaku): V·ρ ≤ 0,9·DWT, atau V·ρ > DWT penuh, atau TEU dibatasi 0,9·DWT/20 t
SAME_PAYLOAD = {"in.okinawa", "in.gerai", "out.indo", "out.hasta"}
#: rantai pelayaran tanpa temuan (payload sama, alat per tambatan sama, bukan petikemas)
CLEAN = {"in.okinawa", "in.gerai", "out.indo"}


@pytest.fixture(scope="module")
def k24() -> Case:
    return load_case(V2 / "cases" / "k24-palu.json")


@pytest.fixture(scope="module")
def k15() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def res(k24):
    return run.calculate(k24)


def excel(var: str, flow: str) -> list[float]:
    return GOLD["series"][var]["values"][flow]


def active(f: str) -> list[int]:
    return [y for y in range(20) if excel("demand", f)[y] > 0]


def test_case_and_source_cells(k24):
    assert k24.meta.id == "k24-palu"
    assert (len(k24.tenants), len(k24.flows), len(k24.ports), len(k24.ships), len(k24.equipment)) == (5, 10, 10, 19, 6)
    ports = k24.by_id("ports")
    assert ports["tokyo"].refs["jarak_nm"] == "Data Pendukung!CN17" and ports["tokyo"].tariff_class == "tokyo"
    assert ports["amamapare"].max_draft_m == pytest.approx(7.2) and ports["balongan"].longest_berth_m is None
    assert {c.tariff_class for c in k24.tariffs.classes} == {p.tariff_class for p in k24.ports}  # satu kelas per pelabuhan
    ships = k24.by_id("ships")
    assert "ship.pt2" not in ships  # kecepatan kosong (asumsi pt2_speed)
    pt5 = ships["ship.pt5"]
    assert (pt5.speed_kn, pt5.ballast_speed_kn, pt5.cargo_capacity_m3) == (7.7, 11.1, 126606)
    assert pt5.refs["cargo_capacity_m3"] == "Data Pendukung!Z16" and ships["ship.pk5"].teu_capacity == 11503
    p = k24.params
    assert (p.discount_rate, p.shipping_escalation, p.teu_weight_mode, p.apply_escalation) == (0.065, 0.01, "per_ship", True)
    assert p.escalate_fuel and p.escalate_tch and p.escalate_port
    assert p.refs["discount_rate"] == "Model Hitung Baru!C475"
    flows = k24.by_id("flows")
    assert flows["in.indo"].volume.refs["initial"] == "Model Hitung Baru!I4"
    assert k24.plans[0].equipment_by_terminal == {"MP": "eq.hmc_3", "CC": "eq.mla_3"}
    tanker = next(t for t in k24.ship_types if t.code == "tanker")
    assert [pt.size for pt in tanker.tch_points] == [27000, 45001, 60001, 80000]


def test_template_round_trip(k15, k24):
    """K24 masuk lewat template (termasuk sheet TCH, Tarif, Tarif tunda): export → import (acuan K15) = hasil identik."""
    data, warnings = write_template(k15, k24)
    assert warnings == []
    c2, w2 = read_template(data, k15)
    assert w2 == []
    ra, rb = run.calculate(k24), run.calculate(c2)
    for var, by in ra.values.items():
        for key, v in by.items():
            assert rb.values[var][key] == pytest.approx(v, rel=1e-12, abs=1e-9), (var, key)


def test_demand(res):
    """Proyeksi = Excel; flow TEU dibulatkan ke atas (A12); kabel: 0,7 t/t bijih ÷ 6 gulungan × 2,7975 t per TEU
    (kemasan, mode berat per kapal) = ROUNDUP Excel."""
    for f in GOLD["flows"]:
        en, ex = res.values["cargo.demand_unit"][f], excel("demand", f)
        if f in PK:
            assert en == [math.ceil(x - 1e-9) for x in ex], f
        else:
            assert en == pytest.approx(ex, rel=1e-12), f
    assert res.values["cargo.box_per_teu"]["out.gerai"] == 6


def test_voyage_chain(res):
    v = res.values
    for f in GOLD["flows"]:
        ys = active(f)
        assert v["voyage.t_sea"][f] == pytest.approx([x if y in ys else 0 for y, x in enumerate(excel("sea_time_days", f))]), f
        freq = v["voyage.freq"][f]
        if f in SAME_PAYLOAD or f in ("in.gajah", "out.gajah"):  # TEU: ⌊0,9·DWT/20⌋ vs ROUNDUP (A51), F sama
            assert freq == pytest.approx(excel("frequency", f)), f
        else:  # A50 (V·ρ s.d. DWT penuh) / A51 (kabel tanpa tara): Excel F = ⌈D / payload Excel⌉
            assert all(excel("frequency", f)[y] == math.ceil(excel("demand", f)[y] / GOLD["payload_excel"][f] - 1e-9)
                       for y in ys), f
            assert all(freq[y] > excel("frequency", f)[y] for y in ys), f
        if f in CLEAN:  # RTD = tSea + q/p_ext + q/p_KEK + 0,9 hari tetap — sama persis
            assert [v["voyage.rtd"][f][y] for y in ys] == pytest.approx([excel("rtd_days", f)[y] for y in ys]), f
            berth = [v["voyage.t_port_kek"][f][y] + 0.25 for y in ys]
            assert berth == pytest.approx([excel("berthing_kek_days", f)[y] for y in ys]), f
    for f in PK:  # A52: berthing petikemas di KEK dihitung dua kali
        y = active(f)[-1]
        assert excel("berthing_kek_days", f)[y] == pytest.approx(2 * (excel("cargo_per_call", f)[y] / 90 / 24 + 0.25))


def test_ship_costs(res, k24):
    v = res.values
    for f in CLEAN:
        for y in active(f):
            esc, n = 1.01 ** y, v["voyage.n_ship"][f][y]
            # A56: BBM Excel = liter (sudah × F) × harga × N kapal; eskalasi Excel di total (Z477)
            assert v["shipcost.fuel_me"][f][y] * n / esc == pytest.approx(excel("fuel_me", f)[y], rel=1e-9), (f, y)
            assert v["shipcost.fuel_ae"][f][y] * n / esc == pytest.approx(excel("fuel_ae", f)[y], rel=1e-9), (f, y)
    ships = k24.by_id("ships")
    for sid, info in GOLD["ships"].items():
        if sid not in v["shipcost.tch_rate"]:
            continue
        rate, ex = v["shipcost.tch_rate"][sid], info["tch_usd_day"]
        if not info["affected_by"]:  # PT, GC: regresi titik (min rentang, tarif) = koefisien Excel AX:AY
            assert rate == pytest.approx(ex, rel=1e-3), sid
        elif info["affected_by"] == ["A55"]:  # PK: regresi rentang TEU dipakai pada DWT
            assert ex == pytest.approx(12.951 * ships[sid].dwt_t + 13058, rel=1e-6) and ex > 8 * rate, sid
        else:  # A49: koefisien a curah kering 0,953 (regresi titik 0,0953)
            assert ex == pytest.approx(0.953 * ships[sid].dwt_t + 13157, rel=1e-6) and ex > 2 * rate, sid


def test_terminal_and_waterside(res):
    v, t, s = res.values, GOLD["terminal"], GOLD["scalars"]
    assert v["terminal.n_berth"]["CC"] == pytest.approx(t["n_berth.CC"]["values"])
    assert v["terminal.n_equip"]["CC"] == pytest.approx(t["n_equip.CC"]["values"])
    assert v["waterside.depth_req"]["MP"][-1] == pytest.approx(s["depth_req.MP"]["value"])  # T 11 m + 1 m
    assert v["waterside.depth_req"]["CC"][-1] == pytest.approx(s["depth_req.CC"]["value"] + 1)  # A63: tanpa clearance
    # A64: Excel regresi jarak = 4,0461·D + 75,33 (+100 m koreksi CC, A63); v2 interpolasi profil EE11:EF29
    assert s["trestle_len.MP"]["value"] == pytest.approx(4.0461 * 12 + 75.3262, rel=1e-4)
    assert v["waterside.trestle_len"]["MP"][-1] == pytest.approx(150 + 50 * 6 / 19)
    # tambatan MP: Excel lebih banyak (A52 petikemas dua kali, A53 panjang kapal × 1,15)
    nb, ex = v["terminal.n_berth"]["MP"], t["n_berth.MP"]["values"]
    assert all(a <= b for a, b in zip(nb, ex, strict=True)) and nb[7] == ex[7] == 1


def test_plan_and_optimizer(k24, res):
    """Rencana kelompok memuat dua kapal gugur (Excel membatasi draft dengan tabel ketik tangan DN7:DN16, A66);
    MILP ≤ rencana kelompok."""
    assert res.reasons == {
        "in.gerai": ["draft 8,6 m > 7,2 m di Port of Amamapare", "LOA 180 m > batas 150 m di Port of Amamapare"],
        "out.hasta": ["draft 11 m > 9 m di Pelabuhan Nusantara Yos Soedarso",
                      "LOA 210 m > batas 150 m di Pelabuhan Nusantara Yos Soedarso"]}
    plan_npv = res.values["obj.npv"]["total"]
    r = solve(build_candidates(k24, "k24-excel"), MilpOptions(mip_gap=0.0, time_limit=60.0))
    assert r.selection is not None and r.evaluation is not None and r.status == "Optimal"
    npv = calculate_npv(k24, "k24-excel", r.selection)
    assert npv == pytest.approx(r.evaluation.npv, rel=1e-9) and npv < plan_npv


def test_audit_ids_documented():
    spec = (V2 / "docs" / "01_SPEC.md").read_text(encoding="utf-8")
    ids = {a for part in ("series", "terminal", "scalars", "ships") for x in GOLD[part].values() for a in x["affected_by"]}
    ids |= {f"A{i}" for i in range(49, 67)}
    assert all(re.search(rf"^\| {a} \|", spec, re.M) for a in ids), sorted(ids)
