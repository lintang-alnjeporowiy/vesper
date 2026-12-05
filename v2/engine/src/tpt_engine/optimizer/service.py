"""Layanan optimasi untuk API (`POST /api/optimize`, Tahap 9b): opsi → ruang keputusan → MILP (atau B&B 9a) → plan
terpilih, NPV MILP, NPV evaluasi ulang `calculate()`, status/gap, jejak konvergensi, optimum per mode, dan data mentah
untuk penjelasan (Tahap 9c)."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

from ..calc import run, waterside
from ..domain.case import Case
from .candidates import MODES, build_candidates, depth_levels
from .enumerate import optimize
from .evaluate import Selection, baseline, components, evaluate
from .explain import FlowExplain, TerminalExplain, explain
from .milp import MilpOptions, solve, solve_by_mode

Mode = Literal["trestle", "mixed", "dredge"]


class OptimizeOptions(BaseModel):
    method: Literal["milp", "bnb"] = Field("milp", description="milp = HiGHS (bawaan); bnb = branch & bound 9a "
                                                               "(pembanding, satu kapal per flow)")
    objective: Literal["npv"] = Field("npv", description="objektif: NPV total cost (unit cost = metrik, §13 no. 2)")
    plan_id: str | None = Field(None, description="plan acuan (staging, θ, baseline & tie-break); default plan pertama")
    phased: bool = Field(False, description="variabel aktif: kapal boleh berganti per tahap horizon.phases")
    modes: list[Mode] = Field(list(MODES), description="batasan: mode perairan yang boleh dipilih")
    fix_ships: dict[str, str] = Field({}, description="batasan: kapal dikunci per flow")
    exclude_ships: list[str] = Field([], description="batasan: kapal yang tidak boleh dipakai")
    fix_equipment: dict[str, str] = Field({}, description="batasan: alat dikunci per terminal")
    time_limit: float = Field(60.0, gt=0, le=600, description="batas waktu per pemecahan MILP, s")
    mip_gap: float = Field(0.001, ge=0, le=1, description="gap relatif MILP (0,1 % bawaan)")
    per_mode: bool = Field(True, description="hitung juga optimum tiap mode perairan")
    tie_break: bool = Field(True, description="seri → kembali ke pilihan plan acuan (ε = 1 Rp)")
    explain: bool = Field(True, description="hitung 3 kandidat terbaik per flow (optimasi ulang terkunci) & batasan "
                                            "aktif (K15 ±6 s)")


class OptimizeRequest(BaseModel):
    case: Case
    options: OptimizeOptions | None = Field(None, description="kosong = opsi bawaan (MILP, 60 s, gap 0,1 %)")


class PlanOut(BaseModel):
    ship_by_flow: dict[str, str]
    ship_by_flow_phase: dict[str, list[str]] = {}
    equipment_by_terminal: dict[str, str]
    waterside_mode: Mode


class TraceOut(BaseModel):
    time: float = Field(description="detik sejak mulai")
    incumbent: float | None = Field(description="solusi terbaik saat itu, Rp")
    bound: float | None = Field(description="batas bawah dual, Rp")
    gap: float | None
    source: str


class ModeOut(BaseModel):
    mode: Mode
    npv: float | None = Field(description="NPV evaluator optimum mode ini, Rp (None = tidak layak)")
    status: str
    gap: float | None
    plan: PlanOut | None


class CandidateOut(BaseModel):
    flow_id: str
    ship_id: str
    equipment_id: str
    terminal_id: str
    pv_ship: float = Field(description="opt.pv_ship, Rp")
    depth: float = Field(description="kedalaman perlu kapal ini, m")
    neq: float = Field(description="alat per tambatan (vessel.neq)")
    selected: bool


class ExcludedOut(BaseModel):
    flow_id: str
    ship_id: str
    equipment_id: str | None
    reasons: list[str]


class ExplainData(BaseModel):
    candidates: list[CandidateOut]
    excluded: list[ExcludedOut]
    depth_levels: dict[str, list[float]]
    components: list[list[str]]
    pv_ship: dict[str, float] = Field(description="PV biaya pelayaran flow terpilih, Rp")
    pv_coupled: dict[str, float] = Field(description="komponen (MP, CC, …) → PV investasi bersama, Rp")
    pv_by_category: dict[str, float] = Field(description="kategori investasi → PV beban modal + O&M, Rp")
    flows: list[FlowExplain] = Field([], description="opt.explain: per flow 3 kandidat terbaik + Δ NPV + alasan, "
                                                     "kapal lebih murah tetapi gugur")
    terminals: list[TerminalExplain] = Field([], description="opt.active_constraints: batasan aktif per terminal")
    seconds: float = Field(0.0, description="waktu penjelasan, s")


class OptimizeResult(BaseModel):
    method: str
    status: str = Field(description="status pemecah (Optimal, Time limit reached, …)")
    exact: bool = Field(description="model eksak (staging per tahap, eskalasi ≤ diskonto); False = didekati")
    proven: bool = Field(description="optimum terbukti dalam gap: status Optimal dan model eksak")
    plan: PlanOut | None
    objective: float | None = Field(description="objektif MILP / B&B, Rp")
    bound: float | None = Field(description="batas bawah dual, Rp")
    gap: float | None
    npv: float | None = Field(description="NPV evaluator atas plan terpilih (= calculate), Rp")
    npv_calculate: float | None = Field(description="obj.npv dari calculate() atas plan terpilih, Rp")
    baseline_npv: float | None = Field(description="NPV plan acuan (Evolver K15 = k15-excel), Rp")
    seconds: float
    precalc_seconds: float
    size: dict[str, int] = {}
    trace: list[TraceOut] = []
    by_mode: list[ModeOut] = []
    explain: ExplainData | None = None
    notes: list[str] = []


def _plan(sel: Selection | None) -> PlanOut | None:
    if sel is None:
        return None
    return PlanOut(ship_by_flow=sel.ship_by_flow, ship_by_flow_phase=sel.ship_by_flow_phase,
                   equipment_by_terminal=sel.equipment_by_terminal, waterside_mode=sel.waterside_mode)


def calculate_npv(case: Case, plan_id: str | None, sel: Selection) -> float:
    """obj.npv dari `calculate()` atas pilihan (mode perairan menggantikan mode plan)."""
    pid, _, _ = run.resolve_plan(case, plan_id, None)
    c2 = case.model_copy(update={"plans": [p.model_copy(update={"waterside_mode": sel.waterside_mode})
                                           if p.id == pid else p for p in case.plans]})
    res = run.calculate(c2, ["agg"], pid, sel.ship_by_flow, sel.equipment_by_terminal, sel.ship_by_flow_phase)
    v = res.values["obj.npv"]["total"]
    assert isinstance(v, float)
    return v


def optimize_case(case: Case, o: OptimizeOptions) -> OptimizeResult:
    t0 = time.perf_counter()
    if o.method == "bnb" and o.phased:
        raise ValueError("metode bnb hanya untuk satu kapal per flow; pakai milp untuk kapal per fase")
    ships: dict[str, list[str]] | None = None
    if o.fix_ships or o.exclude_ships:
        ships = {f.id: [o.fix_ships[f.id]] if f.id in o.fix_ships else
                 [s.id for s in case.ships if s.id not in o.exclude_ships] for f in case.flows}
    equip = {t: [e] for t, e in o.fix_equipment.items()} or None
    cs = build_candidates(case, o.plan_id, ships=ships, equipment=equip)
    modes = tuple(o.modes)
    notes: list[str] = []
    # Tahap 14a: flow tanpa satu pun kandidat layak → optimasi pasti tidak layak; jelaskan sebabnya
    for f in case.flows:
        if not cs.ships(f.id):
            why = sorted({r for x in cs.excluded if x.flow_id == f.id for r in x.reasons})
            notes.append(f"{f.id}: tidak ada kapal layak" + (f" — {'; '.join(why[:4])}" + (" …" if len(why) > 4 else "")
                                                              if why else " (tidak ada kapal kompatibel)"))
    base_npv = None
    if cs.plan is not None:
        b = evaluate(cs, baseline(cs))
        base_npv = b.npv if b.feasible else None
        if not b.feasible:
            notes.append("plan acuan di luar ruang keputusan (batasan/kombinasi dibuang): " + "; ".join(b.reasons))
    trace: list[TraceOut] = []
    size: dict[str, int] = {}
    if o.method == "milp":
        mo = MilpOptions(time_limit=o.time_limit, mip_gap=o.mip_gap, phased=o.phased, modes=modes,
                         tie_break=o.tie_break)
        r = solve(cs, mo)
        sel, status, obj, bound, gap, exact = r.selection, r.status, r.objective, r.bound, r.gap, r.exact
        ev = r.evaluation
        notes += r.notes
        size = r.size
        trace = [TraceOut(**vars(tp)) for tp in r.trace]
        proven = status == "Optimal" and exact
        by_mode = [ModeOut(mode=m, npv=mr.npv, status=mr.status, gap=mr.gap, plan=_plan(mr.selection))  # type: ignore[arg-type]
                   for m, mr in (solve_by_mode(cs, mo).items() if o.per_mode else [])]
    else:
        er = optimize(cs, method="bnb", modes=modes, time_limit=o.time_limit)
        sel, obj, bound, gap = er.selection, er.npv, None, None
        status = "Optimal" if er.proven else "Time limit reached"
        exact = er.method == "bnb"
        proven = er.proven
        ev = evaluate(cs, sel) if sel else None
        by_mode = [ModeOut(mode=m, npv=v, status="Optimal" if er.proven else status, gap=None,  # type: ignore[arg-type]
                           plan=None) for m, v in er.by_mode.items()]
        size = {"nodes": er.stats.nodes, "leaves": er.stats.leaves, "pruned": er.stats.pruned}
    npv_calc = calculate_npv(case, o.plan_id, sel) if sel is not None else None
    explain_data = None
    if sel is not None and ev is not None:
        w = case.kek_site.waterside
        chosen = {(f, s) for f, s in sel.ship_by_flow.items()} | \
            {(f, s) for f, ss in sel.ship_by_flow_phase.items() for s in ss}
        explain_data = ExplainData(
            candidates=[CandidateOut(flow_id=c.flow_id, ship_id=c.ship_id, equipment_id=c.equipment_id,
                                     terminal_id=c.terminal_id, pv_ship=c.pv_ship,
                                     depth=waterside.depth_required(c.ship.draft_m, w),
                                     neq=float(c.chain["vessel.neq"]),  # type: ignore[arg-type]
                                     selected=(c.flow_id, c.ship_id) in chosen and
                                     sel.equipment_by_terminal.get(c.terminal_id) == c.equipment_id)
                        for c in cs.candidates.values()],
            excluded=[ExcludedOut(flow_id=e.flow_id, ship_id=e.ship_id, equipment_id=e.equipment_id,
                                  reasons=e.reasons) for e in cs.excluded],
            depth_levels={t: depth_levels(cs, t) for t, fs in cs.terminal_flows.items() if fs},
            components=[list(c) for c in components(case)],
            pv_ship=ev.pv_ship,
            pv_coupled={"+".join(p.terminals): p.pv for p in ev.parts},
            pv_by_category={k: sum(p.pv_by_category.get(k, 0.0) for p in ev.parts)
                            for k in {k for p in ev.parts for k in p.pv_by_category}})
        if o.explain and ev.feasible:
            ex = explain(cs, sel, ev, time_limit=o.time_limit)
            explain_data.flows, explain_data.terminals, explain_data.seconds = ex.flows, ex.terminals, ex.seconds
    return OptimizeResult(method=o.method, status=status, exact=exact, proven=proven, plan=_plan(sel), objective=obj,
                          bound=bound, gap=gap, npv=ev.npv if ev is not None else None, npv_calculate=npv_calc,
                          baseline_npv=base_npv, seconds=time.perf_counter() - t0, precalc_seconds=cs.seconds,
                          size=size, trace=trace, by_mode=by_mode, explain=explain_data, notes=notes)
