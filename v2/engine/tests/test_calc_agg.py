"""§5.9 Agregasi & objektif (Tahap 8c) vs golden K15.

Pembuktian sama seperti Tahap 5–8b: tiruan rumus Excel (`excel_agg`) = golden `Model!K398:AF409` (TC th −1..20,
K400 investasi awal ÷ 20, TC dengan demand, muatan setara ton N13, UC, PV UC, Σ PV, anuitas, total nominal, K409);
tiruan + semua koreksi (koreksi hulu + investasi + A32, A31, A7) = engine untuk setiap variabel `agg.*` / `obj.npv` dan
setiap kunci. Hitungan tangan: beban modal (CRF, masa konstruksi), O&M, nilai sisa implisit, identitas alokasi
(Σ biaya flow + menganggur = TC), porsi terminal = berth-days / kapasitas BOR maks, NPV, anuitas K15 & levelized, I9.
"""

import json
import math
from pathlib import Path

import pytest
from excel_k15 import (
    AGG_FIXES,
    FIXES,
    INVEST_FIXES,
    STORAGE_FIXES,
    TERMINAL_FIXES,
    TRUCK_FIXES,
    WATERSIDE_FIXES,
    excel_agg,
    excel_chain,
    excel_invest,
    excel_storage,
    excel_terminal,
    excel_trucks,
    excel_waterside,
)

from tpt_engine.calc import agg
from tpt_engine.calc.run import COMPUTES, calculate
from tpt_engine.domain import Case, load_case

V2 = Path(__file__).resolve().parents[2]
GOLDEN = json.loads((Path(__file__).parent / "golden" / "k15_excel.json").read_text(encoding="utf-8"))
FLOWS = GOLDEN["flow_order"]
UPSTREAM = set(FIXES) | set(TERMINAL_FIXES) | set(STORAGE_FIXES) | set(WATERSIDE_FIXES) | set(TRUCK_FIXES)
ALL_FIXES = UPSTREAM | set(INVEST_FIXES) | set(AGG_FIXES)
GA = GOLDEN["aggregate"]


def close(a: float, b: float, rel: float = 1e-9) -> bool:
    return math.isclose(a, b, rel_tol=rel, abs_tol=1e-3)


def all_close(a, b, rel: float = 1e-9) -> bool:
    return len(a) == len(b) and all(close(x, y or 0.0, rel) for x, y in zip(a, b, strict=True))


@pytest.fixture(scope="module")
def case() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def res(case):
    return calculate(case, ["agg"], plan_id="k15-excel")


def _replica(case, fixes, dem=None, vol=None):
    chains = {f: excel_chain(case, GOLDEN, f, fixes, dem[f] if dem else None) for f in FLOWS}
    term = excel_terminal(case, GOLDEN, chains, fixes)
    demands = dem or {f: GOLDEN["flows"][f]["series"]["demand"]["values"] for f in FLOWS}
    store = excel_storage(case, GOLDEN, chains, demands, fixes)
    water = excel_waterside(case, GOLDEN, chains, term, fixes)
    tr = None
    if "A25" in fixes:
        tr = excel_trucks(case, GOLDEN, chains, term, max(water["engine"]["waterside.trestle_len"]["MP"]), demands,
                          fixes)["engine"]
    inv = excel_invest(case, GOLDEN, term, store, water, tr, chains, demands, fixes)
    return excel_agg(case, GOLDEN, chains, inv, store, tr, vol or demands, fixes)


def test_excel_replica_reproduces_golden(case):
    """Tiruan (A7, A31, A32 apa adanya, hulu tanpa koreksi; toleransi 1e-6 seperti rantai per flow) = golden Model!K399:AF399 (th −1..20), K400, K403:AD403,
    N13:AG13, K404:AD404, K405:AD405, K406, K407, K408, K409:AD409, AE409."""
    ex = _replica(case, frozenset())["golden"]
    for key in ("total_cost_rp", "total_cost_with_demand_rp", "ton_equivalent_t", "unit_cost_rp_per_unit",
                "pv_unit_cost", "required_revenue_rp"):
        assert all_close(ex[key], GA[key]["values"], 1e-6), key  # konstanta liter/ton HSD Excel dibulatkan
    for key in ("annualized_initial_investment_rp", "total_pv_unit_cost", "annuity", "grand_total_cost_rp",
                "total_required_revenue_rp"):
        assert close(ex[key], GA[key]["value"], 1e-6), key
    assert GA["discount_rate"]["value"] == case.params.discount_rate


def test_tank_row_missing_from_tc_A32(case):
    """A32: Model!K399 tidak menjumlahkan K384 (tangki CC Rp 42 M di th 10)."""
    tank = GOLDEN["investment"]["storage_cc_rp"]["values"]
    assert sum(tank) == pytest.approx(42e9)
    with_tank = _replica(case, {"A32"})["golden"]["total_cost_rp"]
    without = _replica(case, frozenset())["golden"]["total_cost_rp"]
    diff = [a - b for a, b in zip(with_tank, without, strict=True)]
    assert all(abs(d - x) < 1.0 for d, x in zip(diff, tank, strict=True))


def test_corrected_replica_equals_engine(case, res):
    """Tiruan + semua koreksi + D_TEU engine = engine untuk setiap variabel agg.* & obj.npv dan setiap kunci."""
    v = res.values
    dem = v["cargo.demand_unit"]
    vol = {**v["demand.base"], **v["demand.ratio"]}
    ex = _replica(case, ALL_FIXES, dem, vol)["engine"]
    assert set(ex) == set(COMPUTES["agg"])
    for var, by in ex.items():
        eng = v[var]
        assert set(k for k, s in by.items() if _nz(s)) == set(k for k, s in eng.items() if _nz(s)), var
        for key, s in by.items():
            got = eng.get(key, [0.0] * len(s) if isinstance(s, list) else 0.0)
            if isinstance(s, list):
                assert all_close(s, got), (var, key)
            else:
                assert close(s, got), (var, key)


def _nz(s) -> bool:
    return any(abs(x) > 1e-6 for x in s) if isinstance(s, list) else abs(s) > 1e-6


def test_capital_charge_hand(case, res):
    """Dermaga MP th 0 (300 m × Rp 25 jt = Rp 7,5 M, masa konstruksi 1 th): beban modal 7,5 M × CRF(10 %, 50) =
    Rp 756,4 jt/th sejak th 1; tahap th 5 & th 10 menambah beban yang sama sejak th 6 dan th 11."""
    k = 0.1 / (1 - 1.1**-50)
    berth = res.values["agg.capital"]["berth"]
    mp = [7.5e9 * k * (1 + (t >= 6) + (t >= 11)) for t in range(1, 21)]
    cc = [8.8e9 * k * (t >= 11) for t in range(1, 21)]
    assert all_close(berth, [a + b for a, b in zip(mp, cc, strict=True)])
    assert close(agg.crf(0.1, 50), k) and close(agg.crf(0.0, 4), 0.25)
    # masa konstruksi 2 th: bunga satu tahun dikapitalisasi, beban mulai tahun pakai
    c = agg.capital_charge({0: 100.0}, 2, 0.1, 10, 12)
    assert c[0] == 0.0 and close(c[1], 100 * 1.1 * agg.crf(0.1, 10))
    # PV beban modal ke th 0 = PV investasi bila umur pas habis di akhir horizon (nilai sisa 0)
    assert close(agg.npv(agg.capital_charge({3: 50.0}, 1, 0.1, 5, 8), 0.1), 50 / 1.1**3)
    # umur < sisa horizon → aset dianggap diganti dengan biaya sama, beban berlanjut sampai akhir horizon
    assert agg.capital_charge({3: 50.0}, 1, 0.1, 5, 20)[-1] > 0
    # umur melewati horizon → PV beban < PV investasi (sisanya = nilai sisa implisit)
    assert agg.npv(agg.capital_charge({0: 50.0}, 1, 0.1, 50, 20), 0.1) < 50


def test_tc_npv_and_allocation_identity(res):
    """TC = Σ pelayaran + beban modal + O&M; Σ biaya flow + menganggur = TC; NPV = Σ TC/(1+r)^t."""
    v = res.values
    tc = v["agg.tc"]["total"]
    ship = [sum(x) for x in zip(*v["shipcost.total"].values(), strict=True)]
    exp = [a + b + c for a, b, c in zip(ship, v["agg.capital"]["total"], v["agg.om"]["total"], strict=True)]
    assert all_close(tc, exp)
    fc = [sum(x) for x in zip(*v["agg.flow_cost"].values(), strict=True)]
    assert all_close([a + b for a, b in zip(fc, v["agg.idle"]["total"], strict=True)], tc)
    assert close(v["obj.npv"]["total"], sum(x / 1.1 ** (t + 1) for t, x in enumerate(tc)))
    assert all(x == 0 for x in v["agg.om"]["total"])  # K15: O&M bawaan 0
    # Σ beban modal tanpa investasi sebelum th 1 di TC; investasi nominal tidak masuk TC lagi
    assert not any(x == 0 for x in v["agg.capital"]["total"])


def test_terminal_share_is_berth_days_over_bor_capacity(case, res):
    """Porsi flow di terminal MP = berth-days / (tambatan terpasang × hari kerja × BOR maks); th 1: 1 tambatan."""
    v = res.values
    p = case.params
    cap = 1 * p.working_days_per_year * p.bor_max
    form = {x.id: x.cargo_form for x in case.flows}
    mp = [f for f in FLOWS if f in v["terminal.berth_days"] and form[f] != "CC"]
    bd = {f: v["terminal.berth_days"][f][0] for f in mp}
    # beban grup MP th 1 = dermaga + alat B/M + trestle MP yang dibangun th 0
    k50, k20 = agg.crf(0.1, 50), agg.crf(0.1, 20)
    grp = 7.5e9 * k50 + v["invest.handling"]["MP"][0] * k20 + v["invest.waterside"]["MP"][0] * k50
    used = sum(bd.values()) / cap
    assert 0 < used < 1
    assert close(v["agg.idle"]["MP"][0], grp * (1 - used))
    # flow menanggung porsi berth-days-nya (in.damai: satu-satunya flow MP yang memakai penyimpanan GC di th 1)
    assert v["agg.shared"]["in.damai"][0] > grp * bd["in.damai"] / cap


def test_unit_cost_groups_and_annuity(case, res):
    """UC per flow = biaya flow / muatan satuan flow; kelompok Rp/ton & Rp/TEU; anuitas K15 = Σ PV_UC × CRF(r, 20);
    levelized = Σ PV(biaya) / Σ PV(muatan)."""
    v = res.values
    vol = {**v["demand.base"], **v["demand.ratio"]}
    ton = [f for f in FLOWS if res.units[f] == "ton"]
    cost = [sum(x) for x in zip(*(v["agg.flow_cost"][f] for f in ton), strict=True)]
    d = [sum(x) for x in zip(*(vol[f] for f in ton), strict=True)]
    assert all_close(v["agg.uc"]["ton"], [c / x for c, x in zip(cost, d, strict=True)])
    assert close(v["agg.annuity"]["ton"], sum(v["agg.pv_uc"]["ton"]) * agg.crf(0.1, 20))
    assert close(v["agg.lcu"]["ton"], agg.npv(cost, 0.1) / agg.npv(d, 0.1))
    f = "in.damai"
    assert all_close(v["agg.uc"][f], [c / x for c, x in zip(v["agg.flow_cost"][f], vol[f], strict=True)])
    assert set(v["agg.uc"]) == set(FLOWS) | {"ton", "TEU"}
    # flow yang baru aktif di tengah horizon: anuitas K15 (tahun kosong ikut dirata-rata) < levelized (A33)
    assert v["agg.annuity"]["in.esa"] < v["agg.lcu"]["in.esa"]


def test_discount_rate_I9_and_om_and_life(case, res):
    """I9: discount rate naik → NPV turun (biaya jauh di depan); O&M 2 % infra masuk TC; umur dermaga lebih pendek →
    beban modal dermaga naik."""
    c2 = case.model_copy(deep=True)
    c2.params.discount_rate = 0.12
    assert calculate(c2, ["agg"], plan_id="k15-excel").values["obj.npv"]["total"] < res.values["obj.npv"]["total"]
    c3 = case.model_copy(deep=True)
    c3.params.om_rate_infra = 0.02
    c3.params.economic_life.berth = 25
    r3 = calculate(c3, ["agg"], plan_id="k15-excel").values
    assert close(r3["agg.om"]["berth"][0], 0.02 * 7.5e9)
    assert close(r3["agg.om"]["berth"][-1], 0.02 * (3 * 7.5e9 + 8.8e9))
    assert all(a > b for a, b in zip(r3["agg.capital"]["berth"], res.values["agg.capital"]["berth"], strict=True))
    assert close(r3["agg.capital"]["berth"][0], 7.5e9 * agg.crf(0.1, 25))
    assert r3["obj.npv"]["total"] > res.values["obj.npv"]["total"]


def test_k15_corrected_summary(res):
    """Ringkasan K15 terkoreksi (laporan diff_k15): NPV biaya total dan unit cost per kelompok satuan."""
    v = res.values
    assert 1.0e14 < v["obj.npv"]["total"] < 1.1e14
    assert v["agg.annuity"]["ton"] < GA["annuity"]["value"]  # Excel Rp 550.785/t setara ton
    assert v["agg.annuity"]["TEU"] > v["agg.annuity"]["ton"]
