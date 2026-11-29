"""Laporan optimizer: ruang keputusan, waktu prakalkulasi, NPV rencana kelompok (K15: Evolver, plan k15-excel) vs
optimum enumerasi
(branch & bound eksak, Tahap 9a) dan MILP HiGHS (Tahap 9b: satu kapal, per mode, kapal per fase), perbedaan pilihan.

Jalankan dari folder v2:  uv run --project engine python tools/opt_k15.py [--case k21-gresik] [--method full|bnb|none]
                          [--time-limit DETIK]
(--case: kasus lain di cases/, rencana pembanding = plans[0]; Tahap 12b)
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from tpt_engine.calc import run
from tpt_engine.domain import load_case
from tpt_engine.optimizer.candidates import build_candidates, depth_levels
from tpt_engine.optimizer.enumerate import optimize
from tpt_engine.optimizer.evaluate import baseline, components, evaluate
from tpt_engine.optimizer.milp import MilpOptions, solve, solve_by_mode
from tpt_engine.optimizer.service import calculate_npv

V2 = Path(__file__).resolve().parents[1]


def t(x: float) -> str:
    return f"Rp {x / 1e12:,.3f} T".replace(",", "_").replace(".", ",").replace("_", ".")


def n(x: int) -> str:
    return f"{x:,}".replace(",", ".")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", choices=("full", "bnb", "none"), default="bnb", help="enumerasi 9a (none = lewati)")
    ap.add_argument("--time-limit", type=float, default=None)
    ap.add_argument("--case", default="k15-batam", help="id kasus di cases/ (rencana pembanding = plans[0])")
    a = ap.parse_args()
    case = load_case(V2 / "cases" / f"{a.case}.json")
    plan = case.plans[0].id
    cs = build_candidates(case, plan)
    print(f"Prakalkulasi: {len(cs.candidates)} kandidat (flow × kapal feasible × alat), {len(cs.excluded)} dibuang, "
          f"{cs.seconds:.3f} s")
    for e in cs.excluded:
        print(f"  - {e.flow_id} × {e.ship_id}{' × ' + e.equipment_id if e.equipment_id else ''}: {'; '.join(e.reasons)}")
    print(f"Komponen terminal: {components(case)}")
    for term, fs in cs.terminal_flows.items():
        print(f"  {term}: {len(fs)} flow, {len(cs.equipment[term])} alat, {len(depth_levels(cs, term))} level kedalaman, "
              f"enumerasi penuh {n(cs.size(term))} kombinasi × 3 mode")
    full = cs.size() * 3
    print(f"Enumerasi penuh seluruh kasus: {n(full)} kombinasi (10^{math.log10(full):.1f})")
    base = evaluate(cs, baseline(cs))
    print(f"\nRencana kelompok ({plan}, mode {base.selection.waterside_mode}): NPV {t(base.npv)}"
          + (f" — {'; '.join(base.reasons)}" if base.reasons else ""))
    milp_report(case, cs, base.npv, plan)
    if a.method == "none":
        return
    r = optimize(cs, method=a.method, time_limit=a.time_limit)
    s = r.stats
    print(f"Enumerasi {a.method}: {'terbukti optimum' if r.proven else 'BELUM terbukti (batas habis)'}, "
          f"{n(s.nodes)} simpul, {n(s.leaves)} daun, {n(s.pruned)} dipangkas, {s.seconds:.1f} s")
    for m, v in r.by_mode.items():
        print(f"  mode {m:8s}: {t(v) if v is not None else 'tidak layak'}")
    if r.selection is None or r.npv is None:
        return
    res = run.calculate(case.model_copy(update={"plans": [p.model_copy(update={"waterside_mode": r.selection.waterside_mode})
                                                           for p in case.plans]}),
                        ["agg"], plan, r.selection.ship_by_flow, r.selection.equipment_by_terminal)
    print(f"Optimum: NPV {t(r.npv)} (calculate: {t(res.values['obj.npv']['total'])}), "
          f"selisih vs rencana kelompok {t(r.npv - base.npv)} ({(r.npv / base.npv - 1) * 100:+.2f} %)")
    b = base.selection
    print(f"  mode perairan: {b.waterside_mode} → {r.selection.waterside_mode}")
    for term, e in r.selection.equipment_by_terminal.items():
        print(f"  alat {term}: {b.equipment_by_terminal[term]} → {e}")
    for f, sid in r.selection.ship_by_flow.items():
        mark = "" if b.ship_by_flow[f] == sid else "  *"
        print(f"  {f:12s}: {b.ship_by_flow[f]} → {sid}{mark}")
    for cb in r.parts[r.selection.waterside_mode]:
        print(f"  komponen {cb.terminals}: {t(cb.value)}, kedalaman desain {cb.depth}")


def milp_report(case, cs, base_npv: float, plan: str) -> None:
    exact = MilpOptions(mip_gap=0.0, time_limit=120.0)
    print("\nMILP HiGHS (gap 0):")
    r = solve(cs, exact)
    assert r.selection is not None and r.objective is not None and r.evaluation is not None
    print(f"  satu kapal: {r.status}, objektif {t(r.objective)}, evaluator {t(r.evaluation.npv)}, calculate "
          f"{t(calculate_npv(case, plan, r.selection))}, {r.seconds:.1f} s, {n(r.size['cols'])} kolom, "
          f"{n(r.size['rows'])} baris, {n(r.size['integers'])} bulat; mode {r.selection.waterside_mode}; "
          f"selisih vs rencana kelompok {(r.evaluation.npv / base_npv - 1) * 100:+.2f} %")
    for p in r.trace:
        print(f"    {p.time:5.2f} s  incumbent {t(p.incumbent) if p.incumbent else '–':>16}  "
              f"batas {t(p.bound) if p.bound else '–':>16}  gap {p.gap if p.gap is not None else float('nan'):.4%}"
              f"  ({p.source})")
    for m, mr in solve_by_mode(cs, exact).items():
        print(f"  mode {m:8s}: {t(mr.npv) if mr.npv else 'tidak layak'} ({mr.status}, {mr.seconds:.1f} s)")
    rp = solve(cs, MilpOptions(mip_gap=0.0, time_limit=120.0, phased=True))
    assert rp.selection is not None and rp.evaluation is not None
    print(f"  kapal per fase: {rp.status}, NPV {t(rp.evaluation.npv)} ({(rp.evaluation.npv / r.evaluation.npv - 1) * 100:+.3f} % "
          f"vs satu kapal), {rp.seconds:.1f} s")
    for f, ss in rp.selection.ship_by_flow_phase.items():
        print(f"    {f}: {' → '.join(ss)}")


if __name__ == "__main__":
    main()
