"""§6.2 butir 5 — penjelasan solusi optimizer (Tahap 9c): tiga kandidat terbaik per flow dan batasan aktif.

Keputusan pengguna (2026-11-28):
- **3 kandidat terbaik per flow = optimasi ulang terkunci**: peringkat 1 = solusi; peringkat 2 dan 3 = MILP yang
  melarang kapal peringkat sebelumnya untuk flow itu, sehingga flow lain di komponen terminal yang sama boleh
  menyesuaikan. Alat dan mode perairan tetap seperti solusi (penjelasan fokus ke kapal; komponen lain tidak berubah
  karena mode tetap) → MILP komponen kecil. Δ NPV dievaluasi penuh dengan evaluator (= calculate) dan dipecah:
  pelayaran flow itu, pelayaran flow lain yang menyesuaikan, investasi bersama per kategori.
- **batasan aktif per flow + per terminal**: per flow, kapal yang PV pelayarannya lebih murah dari pilihan tetapi gugur
  kelayakan (draft / dermaga / LOA pelabuhan, batas kedalaman KEK) beserta alasannya; per terminal, kapal penentu &
  level kedalaman, BOR puncak vs maks, alat per tambatan yang terpotong batas terminal, batas kedalaman tiap mode
  perairan (x* tak tercapai / trestle > panjang maks), jumlah kombinasi dibuang.
"""

from __future__ import annotations

import time

from pydantic import BaseModel, Field

from ..calc import vessel, waterside
from .candidates import MODES, CandidateSet, depth_levels
from .evaluate import Evaluation, Selection, components, evaluate
from .milp import MilpOptions, restrict, solve

#: BOR puncak ≥ porsi ini dari BOR maks → ditandai mendekati batas
BOR_NEAR = 0.95
#: label kategori investasi (kunci agg.capital)
CATEGORY_LABEL = {"berth": "tambatan", "handling": "alat B/M", "waterside": "trestle/keruk", "storage": "penyimpanan",
                  "pipeline": "pipa", "yard_equipment": "alat lapangan & truk"}


def _m(x: float) -> str:
    """Rp miliar gaya Indonesia: 1.708,6 M."""
    return f"{abs(x) / 1e9:,.1f}".replace(",", "_").replace(".", ",").replace("_", ".") + " M"


class AltOut(BaseModel):
    rank: int = Field(description="1 = solusi")
    ships: list[str] = Field(description="kapal flow (satu, atau per tahap bila berganti)")
    npv: float | None = Field(description="NPV evaluator dengan kapal ini (flow lain komponen dioptimasi ulang), Rp")
    delta: float | None = Field(description="NPV − NPV solusi, Rp")
    delta_ship: float = Field(0.0, description="Δ PV pelayaran flow ini, Rp")
    delta_others: float = Field(0.0, description="Δ PV pelayaran flow lain yang menyesuaikan, Rp")
    delta_by_category: dict[str, float] = Field({}, description="Δ PV investasi bersama per kategori, Rp")
    adjusted: dict[str, list[str]] = Field({}, description="flow lain yang kapalnya ikut berubah → kapal baru")
    reason: str = ""


class InfeasibleOut(BaseModel):
    ship_id: str
    pv_ship: float = Field(description="PV pelayaran seandainya dipakai, Rp")
    reasons: list[str]


class FlowExplain(BaseModel):
    flow_id: str
    terminal_id: str
    ships: list[str] = Field(description="pilihan solusi (per tahap bila berganti)")
    pv_ship: float
    alternatives: list[AltOut] = Field(description="peringkat 1–3")
    cheaper_infeasible: list[InfeasibleOut] = Field([], description="kapal lebih murah pelayarannya tetapi gugur")


class TerminalExplain(BaseModel):
    terminal_id: str
    equipment_id: str | None
    governing_ship: str | None = Field(description="kapal terdalam terpilih (kapal penentu kedalaman)")
    draft: float
    depth: float = Field(description="kedalaman desain, m")
    level: int = Field(description="indeks level kedalaman (1 = terdangkal)")
    n_levels: int
    bor_peak: float
    bor_year: int
    bor_limit: float
    bor_near_limit: bool
    n_berth: float = Field(description="tambatan akhir horizon")
    neq_capped: list[str] = Field([], description="alat per tambatan terpotong batas terminal")
    mode_limits: dict[str, str] = Field({}, description="mode → batas kedalaman (kosong = tanpa batas)")
    n_excluded: int


class Explanation(BaseModel):
    flows: list[FlowExplain]
    terminals: list[TerminalExplain]
    seconds: float


def _ships_of(sel: Selection, f: str) -> list[str]:
    return list(sel.ship_by_flow_phase.get(f) or [sel.ship_by_flow[f]])


def _categories(ev: Evaluation) -> dict[str, float]:
    out: dict[str, float] = {}
    for p in ev.parts:
        for k, v in p.pv_by_category.items():
            out[k] = out.get(k, 0.0) + v
    return out


def _reason(a: AltOut, ship_name: str) -> str:
    if a.delta is None:
        return "tidak layak"
    parts = [("pelayaran flow ini", a.delta_ship), ("pelayaran flow lain", a.delta_others),
             *((CATEGORY_LABEL.get(k, k), v) for k, v in a.delta_by_category.items())]
    parts = [(k, v) for k, v in parts if abs(v) >= 5e7]
    parts.sort(key=lambda kv: -abs(kv[1]))
    top = "; ".join(f"{k} {'+' if v > 0 else '−'}Rp {_m(v)}" for k, v in parts[:3])
    sign = "+" if a.delta >= 0 else "−"
    return f"{ship_name}: NPV {sign}Rp {_m(a.delta)}" + (f" ({top})" if top else "")


def explain(cs: CandidateSet, sel: Selection, ev: Evaluation, *, time_limit: float = 30.0) -> Explanation:
    """Tiga kandidat terbaik per flow (optimasi ulang terkunci) + batasan aktif solusi."""
    t0 = time.perf_counter()
    case = cs.case
    names = {s.id: s.name for s in case.ships}
    cat0 = _categories(ev)
    phased = bool(sel.ship_by_flow_phase)
    flows: list[FlowExplain] = []
    for comp in components(case):
        sub = restrict(cs, comp)
        fixed_eq = {t: sel.equipment_by_terminal[t] for t in comp if t in sel.equipment_by_terminal}
        for f in [f for t in comp for f in cs.terminal_flows[t]]:
            mine = _ships_of(sel, f)
            alts = [AltOut(rank=1, ships=mine, npv=ev.npv, delta=0.0, reason="solusi optimum")]
            banned = list(dict.fromkeys(mine))
            for rank in (2, 3):
                r = solve(sub, MilpOptions(mip_gap=0.0, time_limit=time_limit, phased=phased,
                                           modes=(sel.waterside_mode,), fix_equipment=fixed_eq,
                                           exclude={f: banned}, tie_break=False))
                if r.selection is None:
                    break
                comp_flows = [g for t in comp for g in cs.terminal_flows[t]]
                ships = {**sel.ship_by_flow, **{g: r.selection.ship_by_flow[g] for g in comp_flows}}
                phase = {g: v for g, v in sel.ship_by_flow_phase.items() if g not in comp_flows}
                phase.update({g: v for g, v in r.selection.ship_by_flow_phase.items() if g in comp_flows})
                s2 = Selection(ships, sel.equipment_by_terminal, sel.waterside_mode, phase)
                e2 = evaluate(cs, s2)
                theirs = _ships_of(s2, f)
                cat2 = _categories(e2)
                a = AltOut(rank=rank, ships=theirs, npv=e2.npv if e2.feasible else None,
                           delta=e2.npv - ev.npv if e2.feasible else None,
                           delta_ship=e2.pv_ship[f] - ev.pv_ship[f],
                           delta_others=sum(e2.pv_ship[g] - ev.pv_ship[g] for g in comp_flows if g != f),
                           delta_by_category={k: cat2.get(k, 0.0) - cat0.get(k, 0.0)
                                              for k in set(cat0) | set(cat2)
                                              if abs(cat2.get(k, 0.0) - cat0.get(k, 0.0)) >= 1.0},
                           adjusted={g: _ships_of(s2, g) for g in comp_flows
                                     if g != f and _ships_of(s2, g) != _ships_of(sel, g)})
                a.reason = _reason(a, " → ".join(names.get(s, s) for s in dict.fromkeys(theirs)))
                alts.append(a)
                banned += [s for s in theirs if s not in banned]
            pv_mine = ev.pv_ship[f]
            cheaper = sorted((InfeasibleOut(ship_id=e.ship_id, pv_ship=e.pv_ship, reasons=e.reasons)
                              for e in cs.excluded if e.flow_id == f and e.pv_ship is not None and e.pv_ship < pv_mine),
                             key=lambda x: x.pv_ship)
            flows.append(FlowExplain(flow_id=f, terminal_id=cs.terminal_of(f), ships=mine, pv_ship=pv_mine,
                                     alternatives=alts, cheaper_infeasible=cheaper))
    order = {f: i for i, f in enumerate(cs.flows)}
    flows.sort(key=lambda x: order[x.flow_id])
    return Explanation(flows=flows, terminals=_terminals(cs, sel, ev), seconds=time.perf_counter() - t0)


def _terminals(cs: CandidateSet, sel: Selection, ev: Evaluation) -> list[TerminalExplain]:
    case = cs.case
    p, site = case.params, case.kek_site
    w = site.waterside
    ships = {s.id: s for s in case.ships}
    uncapped = case.equipment_rules.model_copy(update={"max_per_berth": {}})
    theta = cs.plan.trestle_fraction if cs.plan else None
    out: list[TerminalExplain] = []
    for part in ev.parts:
        v = part.values
        for t in part.terminals:
            fs = cs.terminal_flows[t]
            if not fs:
                continue
            used = {s for f in fs for s in _ships_of(sel, f)}
            gov = max(used, key=lambda s: ships[s].draft_m)
            draft = ships[gov].draft_m
            depth = waterside.depth_required(draft, w)
            levels = depth_levels(cs, t)
            bor = v["terminal.bor"][t]
            assert isinstance(bor, list)
            peak = max(bor)
            nb = v["terminal.n_berth"][t]
            assert isinstance(nb, list)
            capped = []
            for s in sorted(used):
                a = vessel.n_equipment(ships[s], case.equipment_rules, t)
                b = vessel.n_equipment(ships[s], uncapped, t)
                if b > a:
                    capped.append(f"{ships[s].name}: {b} alat per tambatan menurut LOA, dibatasi {a} di {t}")
            limits: dict[str, str] = {}
            for mo in MODES:
                for d in levels:
                    xs = waterside.x_star(site.bathymetry, d)
                    ln = waterside.trestle_length(mo, xs, site.trestle_dredge.trestle_length_m, theta)
                    if ln is None:
                        limits[mo] = f"tidak layak mulai kedalaman {d:.2f} m (x* tidak tercapai di batimetri)"
                        break
                    if site.trestle.max_length_m is not None and ln > site.trestle.max_length_m + 1e-9:
                        limits[mo] = (f"tidak layak mulai kedalaman {d:.2f} m (trestle {ln:.0f} m > maks "
                                      f"{site.trestle.max_length_m:.0f} m)")
                        break
            out.append(TerminalExplain(
                terminal_id=t, equipment_id=sel.equipment_by_terminal.get(t), governing_ship=gov, draft=draft,
                depth=depth, level=levels.index(min(levels, key=lambda x: abs(x - depth))) + 1, n_levels=len(levels),
                bor_peak=peak, bor_year=bor.index(peak) + 1, bor_limit=p.bor_max, bor_near_limit=peak >= BOR_NEAR * p.bor_max,
                n_berth=nb[-1], neq_capped=capped, mode_limits=limits,
                n_excluded=sum(1 for e in cs.excluded if cs.terminal_of(e.flow_id) == t)))
    return out
