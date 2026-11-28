"""Tahap 9a — prakalkulasi kandidat, evaluator terdekomposisi, enumerasi pembanding (SPEC §6).

DoD: evaluator = `calculate(..., ["agg"])` persis (NPV, TC, beban modal & O&M per kategori) untuk plan k15-excel dan
plan acak yang feasible (seed tetap); enumerasi penuh & branch-and-bound pada instance kecil = brute force lewat
`calculate()`; optimum K15 ≤ NPV Evolver (k15-excel).
"""

import itertools
import math
import random
from pathlib import Path

import pytest

from tpt_engine.calc import agg, run
from tpt_engine.domain import Case, load_case
from tpt_engine.optimizer.candidates import MODES, build_candidates, depth_levels
from tpt_engine.optimizer.enumerate import bnb_valid, optimize, optimize_component, subcase
from tpt_engine.optimizer.evaluate import (
    CATEGORIES,
    Selection,
    baseline,
    capital_coef,
    components,
    evaluate,
    evaluate_component,
    om_coef,
)

V2 = Path(__file__).resolve().parents[2]
REL = 1e-12


@pytest.fixture(scope="module")
def case() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def cs(case):
    return build_candidates(case, "k15-excel")


def with_mode(case: Case, mode: str) -> Case:
    c = case.model_copy(deep=True)
    for p in c.plans:
        p.waterside_mode = mode  # type: ignore[assignment]
    return c


def same(ev, res) -> None:
    v = res.values
    assert math.isclose(ev.npv, v["obj.npv"]["total"], rel_tol=REL)
    for a, b in zip(ev.tc, v["agg.tc"]["total"], strict=True):
        assert math.isclose(a, b, rel_tol=REL, abs_tol=1e-3)
    for by, var in ((ev.capital, "agg.capital"), (ev.om, "agg.om")):
        assert set(by) == set(v[var])
        for k, seq in by.items():
            for a, b in zip(seq, v[var][k], strict=True):
                assert math.isclose(a, b, rel_tol=REL, abs_tol=1e-3), (var, k)


def test_candidates_use_feasible_and_record_exclusions(case, cs):
    """Masukan ROADMAP 9 butir 2–3: hanya kapal feasible (bukan sekadar compatible); kombinasi gugur dicatat alasannya.
    K15: 76 kapal feasible MP × 6 alat + 13 CC × 5 alat = 521 kandidat; 21 kapal compatible gugur kelayakan."""
    assert len(cs.candidates) == 521
    assert cs.seconds < 5.0
    assert len(cs.excluded) == 21 and all(e.reasons and e.equipment_id is None for e in cs.excluded)
    res = run.calculate(case, ["voyage"], "k15-excel")
    for f, row in res.feasibility.items():
        assert set(cs.ships(f)) == {s for s, cell in row.items() if cell.ok}
    assert components(case) == [("MP",), ("CC",)]
    assert cs.size("CC") == 5 * 5 * 8 and cs.size() == cs.size("MP") * cs.size("CC")
    assert depth_levels(cs, "CC")[-1] == pytest.approx(1.5 * 14.918)
    assert cs.usable_equipment("MP") == cs.equipment["MP"]


def test_candidate_coefficients_equal_calculate(case, cs):
    """Koefisien per flow (rantai §5.1–5.4, ship-days, berth-days, penyimpanan per flow) = nilai calculate()."""
    res = run.calculate(case, ["storage", "shipcost", "terminal"], "k15-excel")
    base = baseline(cs)
    for f, sid in base.ship_by_flow.items():
        c = cs.get(f, sid, base.equipment_by_terminal[cs.terminal_of(f)])
        assert c is not None
        for var in ("shipcost.total", "voyage.n_ship", "terminal.berth_days", "voyage.consumption"):
            assert c.series(var) == res.values[var][f]
        for var in ("storage.cy", "storage.gc", "storage.silos", "storage.tanks", "storage.throughput"):
            if f in res.values[var]:
                assert c.values[var] == res.values[var][f]
        assert c.pv_ship == pytest.approx(agg.npv(res.values["shipcost.total"][f], case.params.discount_rate), rel=REL)


def test_capital_and_om_coefficients(case):
    """κ_modal & κ_O&M = PV beban modal / O&M per rupiah investasi tahun bangun (agg.capital_charge → agg.npv)."""
    r, n = 0.1, 20
    for lead, life, b in ((1, 50, 0), (1, 20, 9), (2, 15, -1), (1, 10, 19), (1, 30, 20)):
        want = agg.npv(agg.capital_charge({b: 1.0}, lead, r, life, n), r)
        assert capital_coef(r, lead, life, n, b) == pytest.approx(want, rel=REL)
        assert om_coef(r, lead, 0.02, n, b) == pytest.approx(agg.npv(agg.om_cost({b: 1.0}, lead, 0.02, n), r), rel=REL)
    assert capital_coef(r, 1, 20, n, 20) == 0.0  # dipakai th 21 > horizon


def test_evaluator_equals_calculate_k15_excel(case, cs):
    """Plan Evolver k15-excel: NPV Rp 105,18 T terdekomposisi = Σ PV pelayaran + suku terkopel MP + CC."""
    ev = evaluate(cs, baseline(cs))
    assert ev.feasible
    res = run.calculate(case, ["agg"], "k15-excel")
    same(ev, res)
    assert ev.npv == pytest.approx(105.18e12, rel=1e-4)
    assert set(ev.capital) - {"total"} <= set(CATEGORIES)
    assert sum(ev.pv_ship.values()) + ev.pv_coupled == pytest.approx(ev.npv, rel=REL)
    assert [p.terminals for p in ev.parts] == [("MP",), ("CC",)]


def test_evaluator_equals_calculate_random_plans(case, cs):
    """Test properti (seed tetap): 24 pilihan acak kapal × alat × mode yang feasible = calculate() persis."""
    rng = random.Random(9)
    cases = {m: with_mode(case, m) for m in MODES}
    done = 0
    while done < 24:
        eq = {t: rng.choice(cs.usable_equipment(t)) for t in cs.terminal_flows}
        ships = {f: rng.choice(cs.options(f, eq[cs.terminal_of(f)])).ship_id for f in cs.flows}
        sel = Selection(ships, eq, rng.choice(MODES))
        ev = evaluate(cs, sel)
        if not ev.feasible:
            continue
        res = run.calculate(cases[sel.waterside_mode], ["agg"], "k15-excel", ships, eq)
        assert not res.warnings
        same(ev, res)
        done += 1


def test_excluded_combinations_are_infeasible(case, cs):
    """Kapal gugur (THEA tidak layak untuk in.adi) dan mode perairan tidak layak → evaluator menolak, dengan alasan."""
    base = baseline(cs)
    bad = next(e for e in cs.excluded if e.flow_id == "in.adi")
    ev = evaluate(cs, Selection({**base.ship_by_flow, "in.adi": bad.ship_id}, base.equipment_by_terminal, "trestle"))
    assert not ev.feasible and any(bad.reasons[0] in r for r in ev.reasons)
    c2 = case.model_copy(deep=True)
    c2.kek_site.trestle.max_length_m = 520.0  # x* CC 541 m
    cs2 = build_candidates(c2, "k15-excel")
    ev2 = evaluate(cs2, baseline(cs2))
    assert not ev2.feasible and any("panjang maks" in r for r in ev2.reasons)
    assert evaluate(cs2, Selection(base.ship_by_flow, base.equipment_by_terminal, "dredge")).feasible


def test_coupled_terms_monotone_lower_bound(case, cs):
    """Syarat branch & bound: suku terkopel flow sebagian ≤ suku terkopel semua flow (seed tetap, MP & CC)."""
    assert bnb_valid(cs)
    rng = random.Random(4)
    for _ in range(12):
        mode = rng.choice(MODES)
        for comp in components(case):
            eq = {t: rng.choice(cs.usable_equipment(t)) for t in comp}
            flows = [f for t in comp for f in cs.terminal_flows[t]]
            full = {f: rng.choice(cs.options(f, eq[cs.terminal_of(f)])) for f in flows}
            whole = evaluate_component(cs, comp, full, eq, mode)
            sub = {f: c for f, c in full.items() if rng.random() < 0.5}
            part = evaluate_component(cs, comp, sub, eq, mode)
            if whole.feasible:
                assert part.feasible and part.pv <= whole.pv * (1 + 1e-12) + 1e-3


def test_enumeration_small_instance_equals_brute_force(case):
    """Instance kecil (in/out.adi CC + in/out.damai MP, ≤ 3 kapal, 2 alat per terminal): enumerasi penuh dan branch &
    bound = brute force lewat calculate() atas semua kombinasi kapal × alat × mode."""
    small = subcase(case, ["in.damai", "out.damai", "in.adi", "out.adi"])
    full_cs = build_candidates(small, "k15-excel")
    ships = {f: [c.ship_id for c in full_cs.options(f, full_cs.equipment[full_cs.terminal_of(f)][0])][:3]
             for f in full_cs.flows}
    ships["in.damai"] = ships["in.damai"][:2]
    equip = {"MP": ["eq.liebherr_lhm_280", "eq.liebherr_lhm_800"],
             "CC": ["eq.emco_wheaton_b0030_16", "eq.emco_wheaton_b0300_10"]}
    cs = build_candidates(small, "k15-excel", ships=ships, equipment=equip)
    brute: list[tuple[float, Selection]] = []
    cases = {m: with_mode(small, m) for m in MODES}
    flows = cs.flows
    for m in MODES:
        for e_mp, e_cc in itertools.product(equip["MP"], equip["CC"]):
            eq = {"MP": e_mp, "CC": e_cc}
            for combo in itertools.product(*(ships[f] for f in flows)):
                sel = dict(zip(flows, combo, strict=True))
                res = run.calculate(cases[m], ["agg"], "k15-excel", sel, eq)
                opt = next(o for o in res.waterside_options if o.selected)
                if not opt.feasible or any("tidak bisa dihitung" in w for w in res.warnings):
                    continue
                brute.append((res.values["obj.npv"]["total"], Selection(sel, eq, m)))  # type: ignore[arg-type]
    assert len(brute) == 3 * 4 * 2 * 3 * 3 * 3
    best_v, best_sel = min(brute, key=lambda x: x[0])
    for method in ("full", "bnb"):
        r = optimize(cs, method=method)  # type: ignore[arg-type]
        assert r.proven and r.npv == pytest.approx(best_v, rel=REL)
        assert evaluate(cs, r.selection).npv == pytest.approx(best_v, rel=REL)
    for m in MODES:
        want = min(v for v, s in brute if s.waterside_mode == m)
        assert optimize(cs, method="full", modes=(m,)).npv == pytest.approx(want, rel=REL)
    assert best_sel.ship_by_flow == optimize(cs, method="full").selection.ship_by_flow


def test_k15_optimum_not_worse_than_evolver(case, cs):
    """K15, mode trestle (mode plan Evolver): optimum branch & bound terbukti ≤ NPV k15-excel; dicek ulang lewat
    calculate()."""
    base = evaluate(cs, baseline(cs))
    r = optimize(cs, method="bnb", modes=("trestle",))
    assert r.proven and r.selection is not None and r.npv is not None
    assert r.npv <= base.npv
    res = run.calculate(case, ["agg"], "k15-excel", r.selection.ship_by_flow, r.selection.equipment_by_terminal)
    assert res.values["obj.npv"]["total"] == pytest.approx(r.npv, rel=REL)
    cc = optimize_component(cs, ("CC",), "trestle", method="full")
    assert cc is not None and cc.value == pytest.approx(next(p.value for p in r.parts["trestle"]
                                                             if p.terminals == ("CC",)), rel=REL)
