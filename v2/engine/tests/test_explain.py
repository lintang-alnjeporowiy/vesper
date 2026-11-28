"""Tahap 9c — penjelasan solusi optimizer (SPEC §6.5): 3 kandidat terbaik per flow (optimasi ulang terkunci) dan
batasan aktif. Instance in/out.adi (terminal CC) dengan semua kapal feasible: cepat dan bisa dibrute force."""

import itertools
from pathlib import Path

import pytest

from tpt_engine.domain import load_case
from tpt_engine.optimizer.candidates import build_candidates
from tpt_engine.optimizer.enumerate import subcase
from tpt_engine.optimizer.evaluate import Selection, evaluate
from tpt_engine.optimizer.explain import explain
from tpt_engine.optimizer.milp import MilpOptions, solve
from tpt_engine.optimizer.service import OptimizeOptions, optimize_case

V2 = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def setup():
    case = load_case(V2 / "cases" / "k15-batam.json")
    sub = subcase(case, ["in.adi", "out.adi"])
    cs = build_candidates(sub, "k15-excel")
    r = solve(cs, MilpOptions(mip_gap=0.0))
    return sub, cs, r, explain(cs, r.selection, r.evaluation)


def test_top3_equals_locked_brute_force(setup):
    """Peringkat 2 = NPV terbaik dengan kapal flow itu ≠ pilihan (alat & mode solusi tetap, flow lain bebas), lewat
    brute force evaluator; Δ = evaluate − NPV solusi ≥ 0 dan naik menurut peringkat; uraian Δ menjumlah."""
    _, cs, r, ex = setup
    sel = r.selection
    eq = sel.equipment_by_terminal["CC"]
    for fe in ex.flows:
        alts = fe.alternatives
        assert alts[0].rank == 1 and alts[0].delta == 0.0 and len(alts) == 3
        assert all(a.delta is not None and a.delta >= -1.0 for a in alts)
        assert [a.delta for a in alts] == sorted(a.delta for a in alts)
        other = next(f for f in cs.flows if f != fe.flow_id)
        best = min(evaluate(cs, Selection({fe.flow_id: k, other: o}, sel.equipment_by_terminal, sel.waterside_mode)).npv
                   for k, o in itertools.product([c.ship_id for c in cs.options(fe.flow_id, eq)],
                                                 [c.ship_id for c in cs.options(other, eq)])
                   if k != sel.ship_by_flow[fe.flow_id])
        assert alts[1].npv == pytest.approx(best, rel=1e-9)
        for a in alts[1:]:
            s2 = Selection({fe.flow_id: a.ships[0], other: a.adjusted.get(other, [sel.ship_by_flow[other]])[0]},
                           sel.equipment_by_terminal, sel.waterside_mode)
            assert evaluate(cs, s2).npv - r.evaluation.npv == pytest.approx(a.delta, rel=1e-9, abs=1.0)
            assert a.delta_ship + a.delta_others + sum(a.delta_by_category.values()) == pytest.approx(a.delta, abs=1e3)
            assert a.reason.startswith(cs.case.ships[[s.id for s in cs.case.ships].index(a.ships[0])].name)


def test_active_constraints(setup):
    """Batasan aktif: in.adi — SUNDA lebih murah pelayarannya tetapi gugur (draft 13,8 m > 11,5 m Belawan); terminal
    CC — kapal penentu = kapal terdalam terpilih, alat per tambatan terpotong batas 2, BOR di bawah maks."""
    _, cs, r, ex = setup
    fin = next(f for f in ex.flows if f.flow_id == "in.adi")
    sunda = next(c for c in fin.cheaper_infeasible if c.ship_id == "ship.sunda")
    assert sunda.pv_ship < fin.pv_ship and any("13,8 m > 11,5 m" in x for x in sunda.reasons)
    (cc,) = ex.terminals
    ships = {s.id: s for s in cs.case.ships}
    chosen = [r.selection.ship_by_flow[f] for f in cs.flows]
    assert cc.governing_ship == max(chosen, key=lambda s: ships[s].draft_m)
    assert cc.depth == pytest.approx(1.5 * ships[cc.governing_ship].draft_m)
    assert 1 <= cc.level <= cc.n_levels and cc.n_excluded == len(cs.excluded)
    assert any("dibatasi 2 di CC" in x for x in cc.neq_capped)
    assert 0 < cc.bor_peak < cc.bor_limit and not cc.bor_near_limit


def test_service_includes_explanation(setup):
    sub, _, r, _ = setup
    o = optimize_case(sub, OptimizeOptions(mip_gap=0.0, per_mode=False))
    assert o.explain is not None and len(o.explain.flows) == 2 and o.explain.terminals
    assert o.explain.flows[0].alternatives[0].ships == [o.plan.ship_by_flow[o.explain.flows[0].flow_id]]
    o2 = optimize_case(sub, OptimizeOptions(mip_gap=0.0, per_mode=False, explain=False))
    assert o2.explain is not None and not o2.explain.flows
