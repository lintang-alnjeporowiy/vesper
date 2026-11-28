"""Tahap 9b — MILP HiGHS, opsi ganti kapal per fase, endpoint /api/optimize (SPEC §6.4).

DoD: objektif MILP = evaluator 9a (= calculate) untuk solusi apa pun (plan dikunci, satu kapal & per fase); MILP =
enumerasi 9a pada instance kecil (beberapa seed, juga per mode) dan pada K15 (= optimum B&B Rp 102,628 T); kapal per
fase: evaluator = calculate, optimum per fase ≤ optimum satu kapal, = brute force pada instance kecil; staging
incremental → didekati + evaluasi ulang; seri → plan acuan; API.
"""

import itertools
import math
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_engine.calc import run
from tpt_engine.domain import Case, load_case
from tpt_engine.optimizer.candidates import MODES, build_candidates
from tpt_engine.optimizer.enumerate import optimize, subcase
from tpt_engine.optimizer.evaluate import Selection, baseline, evaluate
from tpt_engine.optimizer.milp import MilpOptions, _tie_break, solve, solve_by_mode
from tpt_engine.optimizer.service import OptimizeOptions, calculate_npv, optimize_case

V2 = Path(__file__).resolve().parents[2]
REL = 1e-9
#: optimum B&B 9a K15 (tools/opt_k15.py; test_optimizer membuktikan mode trestle)
K15_OPT = 102_627_867_613_590.74
EXACT = MilpOptions(mip_gap=0.0, time_limit=120.0)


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


def small(case: Case, seed: int, n_ships: int = 2):
    """Instance kecil acak: in/out.adi (CC) + satu pasang flow MP, ≤ n_ships kapal per flow, 2 alat per terminal."""
    rng = random.Random(seed)
    pair = rng.choice(["damai", "fantasi", "esa", "baru"])
    sub = subcase(case, [f"in.{pair}", f"out.{pair}", "in.adi", "out.adi"])
    full = build_candidates(sub, "k15-excel")
    equip = {t: sorted(rng.sample(full.equipment[t], 2)) for t in full.terminal_flows}
    ships = {f: sorted(rng.sample(full.ships(f), min(n_ships if f.endswith(pair) else 3, len(full.ships(f)))))
             for f in full.flows}
    return sub, build_candidates(sub, "k15-excel", ships=ships, equipment=equip)


def test_objective_equals_evaluator_for_any_plan(case, cs):
    """Plan acak dikunci (satu kapal & per fase, ketiga mode): objektif MILP = NPV evaluator (= calculate)."""
    rng = random.Random(5)
    for i in range(6):
        eq = {t: rng.choice(cs.usable_equipment(t)) for t in cs.terminal_flows}
        ships = {f: rng.choice(cs.options(f, eq[cs.terminal_of(f)])).ship_id for f in cs.flows}
        ph = {f: [rng.choice(cs.options(f, eq[cs.terminal_of(f)])).ship_id for _ in range(3)]
              for f in cs.flows if i % 2 and rng.random() < 0.5}
        sel = Selection(ships, eq, MODES[i % 3], ph)  # type: ignore[arg-type]
        ev = evaluate(cs, sel)
        assert ev.feasible
        r = solve(cs, MilpOptions(mip_gap=0.0, phased=bool(ph), tie_break=False), fix=sel)
        assert r.status == "Optimal" and r.objective == pytest.approx(ev.npv, rel=REL)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_milp_equals_enumeration_small(case, seed):
    """Instance kecil acak: MILP (gap 0) = enumerasi penuh 9a, keseluruhan dan per mode perairan."""
    _, cs = small(case, seed)
    full = optimize(cs, method="full")
    r = solve(cs, EXACT)
    assert r.exact and r.status == "Optimal"
    assert r.objective == pytest.approx(full.npv, rel=REL) and r.evaluation.npv == pytest.approx(full.npv, rel=REL)
    for m, mr in solve_by_mode(cs, EXACT).items():
        assert mr.npv == pytest.approx(full.by_mode[m], rel=REL), m


def test_milp_k15_equals_bnb_optimum(case, cs):
    """K15: MILP (gap 0) = optimum B&B 9a Rp 102,628 T; dievaluasi ulang calculate() sama dan ≤ Evolver; jejak
    konvergensi: incumbent tidak naik, batas bawah ≤ incumbent, titik akhir gap 0."""
    r = solve(cs, EXACT)
    assert r.exact and r.status == "Optimal" and r.selection is not None
    assert r.objective == pytest.approx(K15_OPT, rel=REL)
    assert r.evaluation.npv == pytest.approx(r.objective, rel=REL)
    assert calculate_npv(case, "k15-excel", r.selection) == pytest.approx(r.objective, rel=REL)
    assert r.evaluation.npv <= evaluate(cs, baseline(cs)).npv
    assert r.selection.waterside_mode == "dredge"
    assert r.selection.equipment_by_terminal == {"MP": "eq.liebherr_lhm_800", "CC": "eq.emco_wheaton_b0030_16"}
    inc = [p.incumbent for p in r.trace if p.incumbent is not None]
    assert inc and all(b <= a * (1 + 1e-12) for a, b in itertools.pairwise(inc))
    assert all(p.bound <= p.incumbent * (1 + 1e-9) for p in r.trace if p.bound is not None and p.incumbent is not None)
    assert r.trace[-1].source == "final" and r.trace[-1].gap == pytest.approx(0.0, abs=1e-9)
    assert r.seconds < 30.0


def test_phased_plan_calculate_splices_per_year(case, cs):
    """Kapal per fase di calculate(): seri disambung per tahun, skalar kapal jadi seri per tahun; evaluator = calculate
    (plan acak, seed tetap); validasi jumlah kapal per fase."""
    ph = {"in.fantasi": ["ship.ever_bliss", "ship.integra", "ship.integra"]}
    res = run.calculate(case, ["agg"], "k15-excel", ship_by_flow_phase=ph)
    assert res.ship_by_flow_phase == ph and not res.warnings
    pay = res.values["vessel.payload"]["in.fantasi"]
    assert isinstance(pay, list) and pay[0] != pay[-1] and pay[5] == pay[-1]
    one = run.calculate(case, ["voyage"], "k15-excel", {"in.fantasi": "ship.integra"})
    assert res.values["voyage.n_ship"]["in.fantasi"][5:] == one.values["voyage.n_ship"]["in.fantasi"][5:]
    assert res.values["waterside.gov_draft"]["MP"][0] == max(s.draft_m for s in case.ships
                                                             if s.id in ("ship.aetos", "ship.ever_bliss"))
    rng = random.Random(3)
    for _ in range(4):
        eq = {t: rng.choice(cs.usable_equipment(t)) for t in cs.terminal_flows}
        ships = {f: rng.choice(cs.options(f, eq[cs.terminal_of(f)])).ship_id for f in cs.flows}
        phs = {f: [rng.choice(cs.options(f, eq[cs.terminal_of(f)])).ship_id for _ in range(3)]
               for f in cs.flows if rng.random() < 0.6}
        m = rng.choice(MODES)
        ev = evaluate(cs, Selection(ships, eq, m, phs))
        r2 = run.calculate(with_mode(case, m), ["agg"], "k15-excel", ships, eq, phs)
        assert ev.npv == pytest.approx(r2.values["obj.npv"]["total"], rel=1e-12)
    with pytest.raises(ValueError, match="per fase"):
        run.calculate(case, ["demand"], "k15-excel", ship_by_flow_phase={"in.adi": ["ship.thea"]})
    bad = case.model_dump()
    bad["plans"][0]["ship_by_flow_phase"] = {"in.adi": ["ship.thea"]}
    with pytest.raises(ValueError, match="satu per tahap"):
        Case.model_validate(bad)


def test_phased_milp_equals_brute_force(case):
    """Instance kecil (in/out.adi, 2 kapal, 1 alat): MILP per fase = brute force 8² kombinasi × 3 mode lewat evaluator;
    optimum per fase ≤ optimum satu kapal."""
    sub = subcase(case, ["in.adi", "out.adi"])
    full = build_candidates(sub, "k15-excel")
    ships = {f: full.ships(f)[:2] for f in full.flows}
    cs = build_candidates(sub, "k15-excel", ships=ships, equipment={"CC": ["eq.emco_wheaton_b0030_16"]})
    best = math.inf
    for m in MODES:
        for a, b in itertools.product(itertools.product(*[ships["in.adi"]] * 3),
                                      itertools.product(*[ships["out.adi"]] * 3)):
            sel = Selection({"in.adi": a[0], "out.adi": b[0]}, {"CC": "eq.emco_wheaton_b0030_16"}, m,  # type: ignore[arg-type]
                            {"in.adi": list(a), "out.adi": list(b)})
            ev = evaluate(cs, sel)
            if ev.feasible:
                best = min(best, ev.npv)
    r = solve(cs, MilpOptions(mip_gap=0.0, phased=True))
    assert r.objective == pytest.approx(best, rel=REL) and r.evaluation.npv == pytest.approx(best, rel=REL)
    assert r.evaluation.npv <= solve(cs, EXACT).evaluation.npv * (1 + 1e-12)


def test_incremental_staging_is_approximated(case):
    """Staging incremental tidak linear: MILP memakai staging per tahap (didekati), solusi dievaluasi ulang pada
    staging asli = calculate()."""
    sub, cs = small(case, 1)
    sub2 = sub.model_copy(deep=True)
    sub2.plans[0].staging = "incremental"
    cs2 = build_candidates(sub2, "k15-excel", ships={f: cs.ships(f) for f in cs.flows},
                           equipment={t: e for t, e in cs.equipment.items()})
    r = solve(cs2, EXACT)
    assert not r.exact and any("didekati" in n for n in r.notes)
    assert r.evaluation is not None and r.evaluation.feasible
    assert calculate_npv(sub2, "k15-excel", r.selection) == pytest.approx(r.evaluation.npv, rel=1e-12)


def test_tie_break_prefers_reference_plan(case):
    """Seri (alat & kapal kembar identik): pilihan kembali ke plan acuan."""
    sub = subcase(case, ["in.adi", "out.adi"])
    d = sub.model_dump()
    eq0 = next(e for e in d["equipment"] if e["id"] == d["plans"][0]["equipment_by_terminal"]["CC"])
    d["equipment"].insert(0, {**eq0, "id": "eq.copy", "name": "salinan"})
    sh0 = next(s for s in d["ships"] if s["id"] == d["plans"][0]["ship_by_flow"]["in.adi"])
    d["ships"].insert(0, {**sh0, "id": "ship.copy", "name": "SALINAN"})
    c2 = Case.model_validate(d)
    cs = build_candidates(c2, "k15-excel")
    base = baseline(cs)
    twin = Selection({**base.ship_by_flow, "in.adi": "ship.copy"}, {"CC": "eq.copy"}, base.waterside_mode)
    ev = evaluate(cs, twin)
    sel, ev2 = _tie_break(cs, twin, ev)
    assert sel.equipment_by_terminal["CC"] == base.equipment_by_terminal["CC"]
    assert sel.ship_by_flow["in.adi"] == base.ship_by_flow["in.adi"]
    assert ev2.npv == pytest.approx(ev.npv, abs=1.0)
    r = solve(cs, EXACT)
    assert "eq.copy" not in r.selection.equipment_by_terminal.values()
    assert "ship.copy" not in r.selection.ship_by_flow.values()


def test_optimize_service_and_api(case):
    """POST /api/optimize: plan, NPV MILP = evaluator = calculate, terbukti, jejak, per mode, data penjelasan; bnb;
    batasan (kunci kapal, mode); bnb + per fase → 422."""
    sub = subcase(case, ["in.adi", "out.adi"])
    client = TestClient(app)
    body = {"case": sub.model_dump(mode="json"), "options": {"mip_gap": 0.0}}
    r = client.post("/api/optimize", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["proven"] and j["exact"] and j["status"] == "Optimal"
    assert j["npv"] == pytest.approx(j["objective"], rel=REL) and j["npv_calculate"] == pytest.approx(j["npv"], rel=REL)
    assert j["npv"] <= j["baseline_npv"] and j["trace"] and len(j["by_mode"]) == 3
    assert min(m["npv"] for m in j["by_mode"]) == pytest.approx(j["npv"], rel=REL)
    ex = j["explain"]
    assert ex["components"] == [["MP"], ["CC"]] and ex["excluded"] and any(c["selected"] for c in ex["candidates"])
    assert sum(ex["pv_ship"].values()) + sum(ex["pv_coupled"].values()) == pytest.approx(j["npv"], rel=REL)
    b = client.post("/api/optimize", json={**body, "options": {"method": "bnb", "per_mode": False}}).json()
    assert b["proven"] and b["npv"] == pytest.approx(j["npv"], rel=REL)
    o = optimize_case(sub, OptimizeOptions(mip_gap=0.0, modes=["trestle"], fix_ships={"out.adi": "ship.thea"},
                                           per_mode=False))
    assert o.plan.waterside_mode == "trestle" and o.plan.ship_by_flow["out.adi"] == "ship.thea"
    assert o.npv >= j["npv"]
    bad = client.post("/api/optimize", json={**body, "options": {"method": "bnb", "phased": True}})
    assert bad.status_code == 422


def test_tie_break_respects_allowed_modes(case):
    """Regresi (ditemukan saat verifikasi layar 10): plan acuan bermode trestle (termurah), trestle dilarang → solusi tetap di mode yang
    diizinkan walau trestle lebih murah (tie-break tidak boleh melanggar batasan)."""
    sub = subcase(case, ["in.adi", "out.adi"])
    d = sub.model_dump()
    d["plans"][0]["waterside_mode"] = "trestle"  # termurah untuk CC
    c2 = Case.model_validate(d)
    o = optimize_case(c2, OptimizeOptions(mip_gap=0.0, modes=["mixed", "dredge"], per_mode=False, explain=False))
    assert o.plan.waterside_mode in ("mixed", "dredge")
    assert o.npv == pytest.approx(o.objective, rel=REL)
