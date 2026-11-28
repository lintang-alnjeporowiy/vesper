"""Tahap 10 — skenario & sensitivitas (SPEC §9, layar 11).

Override parameter menghasilkan kasus valid = edit manual; KPI skenario = calculate() langsung; skenario bawaan K15
(Evolver Rp 105,179 T, Optimum v2 Rp 102,628 T, HSD +20 % dari optimum dengan rencana dikunci); tornado: titik nol =
basis, arah masuk akal, I9 konsisten dengan layar 9 (r 12 % → Rp 88,00 T); API.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_engine.calc import run
from tpt_engine.domain import Case, load_case
from tpt_engine.domain.case import Override, Scenario
from tpt_engine.scenario.compare import ACTIVE, evaluate_scenarios, kpi_of
from tpt_engine.scenario.overrides import OverrideError, apply_to_case, merge_changes
from tpt_engine.scenario.sensitivity import DEFAULT_PARAMS, SensParam, sensitivity

V2 = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def case() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


def with_scenarios(case: Case, scs: list[Scenario]) -> Case:
    d = case.model_dump()
    d["scenarios"] = [s.model_dump() for s in scs]
    return Case.model_validate(d)


def test_overrides_equal_manual_edits(case):
    """set / scale / add, pemilih kunci (fuels[HSD], classes[utama]) & wildcard; hasil = edit manual dan tetap valid."""
    ovs = [Override(path="params.fuels[HSD].price_rp_per_l", mode="scale", value=1.2),
           Override(path="params.discount_rate", mode="set", value=0.12),
           Override(path="flows[*].volume.growth_rate", mode="add", value=0.01),
           Override(path="tariffs.classes[utama].labuh_domestic_rp_per_gt", mode="scale", value=2.0)]
    c2, ch = apply_to_case(case, ovs)
    manual = case.model_copy(deep=True)
    next(f for f in manual.params.fuels if f.code == "HSD").price_rp_per_l *= 1.2
    manual.params.discount_rate = 0.12
    for f in manual.flows:
        if f.volume.mode == "independent":
            f.volume.growth_rate += 0.01
    next(t for t in manual.tariffs.classes if t.tariff_class == "utama").labuh_domestic_rp_per_gt *= 2.0
    assert c2.model_dump() == manual.model_dump()
    assert len(ch) == 1 + 1 + 5 + 1  # 5 flow independen (flow rasio tanpa growth_rate dilewati wildcard)
    assert ch[0].path == ["params", "fuels", 1, "price_rp_per_l"] and ch[0].old == 24000.0 and ch[0].new == 28800.0
    assert case.params.discount_rate == 0.1  # kasus asal tidak berubah
    merged = merge_changes(ch, apply_to_case(c2, [Override(path="params.discount_rate", value=0.1)])[1])
    assert all(c.path != ["params", "discount_rate"] for c in merged)  # kembali ke nilai asal → bukan perubahan


@pytest.mark.parametrize(("ov", "msg"), [
    (Override(path="params.tidak_ada", value=1), "field 'tidak_ada'"),
    (Override(path="params.fuels[XYZ].price_rp_per_l", value=1), "elemen 'XYZ'"),
    (Override(path="params.bor_max", value=1.5), "tidak valid"),
    (Override(path="meta.name", mode="scale", value=2), "butuh angka"),
    (Override(path="flows[*].volume.tidak_ada", value=1), "tidak cocok"),
    (Override(path="params..x", value=1), "tidak valid"),
])
def test_override_errors(case, ov, msg):
    with pytest.raises(OverrideError, match=msg):
        apply_to_case(case, [ov])


def test_scenario_integrity(case):
    with pytest.raises(ValueError, match="basis 'nope' tidak dikenal"):
        with_scenarios(case, [Scenario(id="a", name="A", base="nope")])
    with pytest.raises(ValueError, match="melingkar"):
        with_scenarios(case, [Scenario(id="a", name="A", base="b"), Scenario(id="b", name="B", base="a")])
    with pytest.raises(ValueError, match="id ganda"):
        with_scenarios(case, [Scenario(id="a", name="A"), Scenario(id="a", name="B")])


def test_k15_default_scenarios(case):
    """Skenario bawaan K15: Evolver = Rp 105,179 T (= kolom kasus aktif), Optimum v2 (optimasi ulang) = Rp 102,628 T,
    HSD +20 % mewarisi rencana optimum (dikunci) dan NPV naik; KPI = calculate() langsung."""
    assert [s.id for s in case.scenarios] == ["evolver", "optimum", "hsd20"]
    r = {x.id: x for x in evaluate_scenarios(case).results}
    assert all(x.ok for x in r.values())
    assert r["evolver"].kpi.npv == pytest.approx(105.179e12, rel=1e-4) == r[ACTIVE].kpi.npv
    assert r["optimum"].optimized and r["optimum"].kpi.npv == pytest.approx(102_627_867_613_590.74, rel=1e-9)
    assert r["optimum"].kpi.waterside_mode == "dredge"
    h = r["hsd20"]
    assert not h.optimized and h.plan.ship_by_flow == r["optimum"].plan.ship_by_flow
    assert h.kpi.npv > r["optimum"].kpi.npv
    assert [c.path for c in h.changes] == [["params", "fuels", 1, "price_rp_per_l"]]
    direct = run.calculate(case, ["agg"], "k15-excel")
    k = kpi_of(direct)
    assert r["evolver"].kpi == k
    assert k.annuity["ton"] == direct.values["agg.annuity"]["ton"]
    assert k.berths_end == {t: s[-1] for t, s in direct.values["terminal.n_berth"].items()}
    assert k.ships_end == sum(s[-1] for s in direct.values["voyage.n_ship"].values())


def test_child_scenario_plan_and_overrides_chain(case):
    """Rantai basis: override basis lalu override anak; rencana sendiri menggantikan rencana basis; galat override →
    ok = False dengan alasan, skenario lain tetap dihitung."""
    alt = case.plans[0].model_copy(update={"waterside_mode": "dredge"})
    c2 = with_scenarios(case, [
        Scenario(id="a", name="A", overrides=[Override(path="params.usd_rate", mode="scale", value=1.1)]),
        Scenario(id="b", name="B", base="a", overrides=[Override(path="params.usd_rate", mode="scale", value=1.1)],
                 plan=alt),
        Scenario(id="bad", name="Bad", overrides=[Override(path="params.nope", value=1)])])
    r = {x.id: x for x in evaluate_scenarios(c2, include_active=False).results}
    assert r["b"].changes[0].new == pytest.approx(case.params.usd_rate * 1.21)
    assert r["b"].changes[0].old == case.params.usd_rate
    assert r["b"].kpi.waterside_mode == "dredge" and r["a"].kpi.waterside_mode == "trestle"
    assert not r["bad"].ok and "nope" in r["bad"].error


def test_tornado_directions_and_i9(case):
    """Titik nol = basis; BBM naik → NPV naik; discount naik → NPV turun; discount 12 % = Rp 88,00 T (layar 9, I9);
    urut menurut rentang dampak; ±8 ms per titik."""
    zero = SensParam(id="z", label="nol", paths=["params.discount_rate"], mode="set", low=0.1, high=0.1)
    s = sensitivity(case, None, [*DEFAULT_PARAMS, zero], ["npv", "annuity_ton"])
    rows = {r.id: r for r in s.rows}
    assert s.base_kpi["npv"] == pytest.approx(105.179e12, rel=1e-4)
    assert rows["z"].delta_low_pct["npv"] == pytest.approx(0.0, abs=1e-12) and rows["z"].swing == pytest.approx(0.0)
    assert rows["fuel"].delta_high_pct["npv"] > 0 > rows["fuel"].delta_low_pct["npv"]
    assert rows["discount"].delta_high_pct["npv"] < 0 < rows["discount"].delta_low_pct["npv"]
    assert rows["discount"].kpi_high["npv"] == pytest.approx(88.00e12, rel=1e-3)
    assert rows["growth"].delta_high_pct["npv"] > 0
    assert all(r.error is None for r in s.rows)
    swings = [r.swing for r in s.rows]
    assert swings == sorted(swings, reverse=True)
    assert s.seconds < 5.0


def test_api_scenarios_and_sensitivity(case):
    client = TestClient(app)
    c2 = with_scenarios(case, [Scenario(id="evolver", name="Evolver"),
                               Scenario(id="hsd", name="HSD +20 %", base="evolver",
                                        overrides=[Override(path="params.fuels[HSD].price_rp_per_l", mode="scale",
                                                            value=1.2)])])
    body = {"case": c2.model_dump(mode="json")}
    r = client.post("/api/scenarios", json=body)
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert [x["id"] for x in res] == [ACTIVE, "evolver", "hsd"]
    assert res[2]["kpi"]["npv"] > res[1]["kpi"]["npv"] and res[2]["changes"][0]["new"] == 28800.0
    s = client.post("/api/sensitivity", json={**body, "scenario_id": "hsd"})
    assert s.status_code == 200, s.text
    j = s.json()
    assert j["base_kpi"]["npv"] == pytest.approx(res[2]["kpi"]["npv"], rel=1e-12)
    assert len(j["rows"]) == len(DEFAULT_PARAMS) and j["defaults"]
    bad = client.post("/api/sensitivity", json={**body, "scenario_id": "nope"})
    assert bad.status_code == 422
