"""Evaluasi skenario & KPI pembanding (Tahap 10, SPEC §9 / layar 11).

Keputusan pengguna (2026-11-28): skenario disimpan di file kasus (`Case.scenarios`); rencana skenario = rencana
sendiri bila diisi, selain itu hasil optimasi ulang (`optimize`, MILP tanpa per mode & penjelasan) atau rencana basis
(berantai) — rencana kasus `plans[0]` untuk skenario tanpa basis (setelah override-nya diterapkan). Override basis
diterapkan dulu, lalu override skenario. KPI dihitung dengan `calculate(..., ["agg"])` atas kasus skenario.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from ..calc import run
from ..domain.case import Case, Plan, Scenario
from .overrides import Change, OverrideError, apply_to_case, merge_changes

ACTIVE = "__active__"  # kolom kasus aktif (rencana manual UI)


class Kpi(BaseModel):
    """`scn.kpi` — indikator pembanding skenario."""

    npv: float = Field(description="obj.npv, Rp")
    tc_total: float = Field(description="Σ TC nominal 20 th, Rp")
    annuity: dict[str, float] = Field(description="agg.annuity per kelompok (ton, TEU), Rp/satuan")
    lcu: dict[str, float] = Field(description="agg.lcu per kelompok (ton, TEU), Rp/satuan")
    invest_total: float = Field(description="Σ invest.total nominal, Rp")
    invest_initial: float = Field(description="investasi yang dibangun sebelum tahun operasi 1, Rp")
    capital_total: float = Field(description="Σ beban modal agg.capital, Rp")
    idle_total: float = Field(description="Σ kapasitas menganggur agg.idle, Rp")
    ships_end: float = Field(description="Σ kapal (voyage.n_ship) tahun terakhir")
    berths_end: dict[str, float] = Field(description="tambatan per terminal tahun terakhir")
    waterside_mode: str


class ChangeOut(BaseModel):
    path: list[str | int] = Field(description="jalur konkret di Case (field, indeks list)")
    old: Any = None
    new: Any = None
    label: str = ""


class ScenarioResult(BaseModel):
    id: str
    name: str
    base: str | None = None
    ok: bool
    error: str | None = None
    plan: Plan | None = Field(None, description="rencana yang dipakai skenario (terselesaikan)")
    optimized: bool = Field(False, description="rencana hasil optimasi ulang")
    optimize_status: str | None = None
    kpi: Kpi | None = None
    changes: list[ChangeOut] = Field([], description="perubahan parameter relatif ke kasus (untuk 'Muat ke kasus aktif')")
    warnings: list[str] = []
    seconds: float = 0.0


@dataclass
class Resolved:
    case: Case  # kasus skenario (override diterapkan; plans[0] = rencana skenario)
    plan: Plan | None
    changes: list[Change] = field(default_factory=list)
    optimized: bool = False
    optimize_status: str | None = None


def with_plan(case: Case, plan: Plan | None) -> Case:
    """Kasus dengan `plan` sebagai rencana pertama (aktif)."""
    if plan is None:
        return case
    return case.model_copy(update={"plans": [plan, *[p for p in case.plans if p.id != plan.id]]})


def resolve(case: Case, sid: str, memo: dict[str, Resolved], *, time_limit: float = 60.0) -> Resolved:
    """Kasus & rencana skenario (rantai basis, optimasi ulang bila diminta). Hasil disimpan di `memo`."""
    if sid in memo:
        return memo[sid]
    sc: Scenario = case.by_id("scenarios")[sid] if sid in {s.id for s in case.scenarios} else None  # type: ignore[assignment]
    if sc is None:
        raise ValueError(f"skenario '{sid}' tidak ada di kasus")
    if sc.base:
        b = resolve(case, sc.base, memo, time_limit=time_limit)
        base_case, base_plan, base_changes = b.case, b.plan, b.changes
    else:
        base_case, base_plan, base_changes = case, None, []
    cs, ch = apply_to_case(base_case, sc.overrides)
    if base_plan is None:  # tanpa basis: rencana kasus setelah override (override boleh mengubah plans[0])
        base_plan = cs.plans[0] if cs.plans else None
    plan, optimized, status = base_plan, False, None
    if sc.plan is not None:
        plan = sc.plan
    elif sc.optimize:
        from ..optimizer.service import OptimizeOptions, optimize_case

        r = optimize_case(with_plan(cs, base_plan), OptimizeOptions(per_mode=False, explain=False,
                                                                      time_limit=time_limit))
        status = r.status
        if r.plan is not None:
            ref = base_plan or Plan(id="opt", name="optimum", ship_by_flow={}, equipment_by_terminal={},
                                    waterside_mode="trestle")
            plan = ref.model_copy(update={
                "id": ref.id, "name": f"{ref.name} · optimum {sc.name}", "ship_by_flow": r.plan.ship_by_flow,
                "ship_by_flow_phase": r.plan.ship_by_flow_phase, "equipment_by_terminal": r.plan.equipment_by_terminal,
                "waterside_mode": r.plan.waterside_mode})
            optimized = True
    res = Resolved(with_plan(cs, plan), plan, merge_changes(base_changes, ch), optimized, status)
    memo[sid] = res
    return res


def kpi_of(res: run.CalcResult) -> Kpi:
    v = res.values

    def tot(var: str, key: str = "total") -> float:
        s = v.get(var, {}).get(key)
        return float(sum(s)) if isinstance(s, list) else float(s or 0.0)

    inv = v.get("invest.total", {}).get("total")
    initial = sum(x for i, x in enumerate(inv) if res.invest_start_year + i <= 0) if isinstance(inv, list) else 0.0
    ships = sum(s[-1] for s in v.get("voyage.n_ship", {}).values() if isinstance(s, list) and s)
    plan = res.plan_id
    return Kpi(npv=tot("obj.npv"), tc_total=tot("agg.tc"),
               annuity={k: float(x) for k, x in v.get("agg.annuity", {}).items() if k in ("ton", "TEU") and not isinstance(x, list)},
               lcu={k: float(x) for k, x in v.get("agg.lcu", {}).items() if k in ("ton", "TEU") and not isinstance(x, list)},
               invest_total=tot("invest.total"), invest_initial=float(initial), capital_total=tot("agg.capital"),
               idle_total=tot("agg.idle"), ships_end=float(ships),
               berths_end={t: float(s[-1]) for t, s in v.get("terminal.n_berth", {}).items() if isinstance(s, list) and s},
               waterside_mode=next((o.mode for o in res.waterside_options if o.selected), plan or ""))


def calc(case: Case) -> run.CalcResult:
    """calculate(…, ["agg"]) atas rencana pertama kasus."""
    return run.calculate(case, ["agg"], case.plans[0].id if case.plans else None)


class ScenarioRequest(BaseModel):
    case: Case = Field(description="kasus aktif; plans[0] = rencana manual UI (kolom kasus aktif & rencana skenario "
                                   "tanpa basis)")
    scenario_ids: list[str] | None = Field(None, description="skenario yang dievaluasi (kosong = semua)")
    include_active: bool = Field(True, description="tambahkan kolom kasus aktif (rencana manual)")
    time_limit: float = Field(60.0, gt=0, le=600, description="batas waktu optimasi ulang per skenario, s")


class ScenarioResponse(BaseModel):
    results: list[ScenarioResult]
    seconds: float


def evaluate_scenarios(case: Case, ids: list[str] | None = None, *, include_active: bool = True,
                       time_limit: float = 60.0) -> ScenarioResponse:
    """`scn.kpi` untuk kasus aktif dan setiap skenario (urut kasus)."""
    t0 = time.perf_counter()
    out: list[ScenarioResult] = []
    if include_active:
        t1 = time.perf_counter()
        r = calc(case)
        out.append(ScenarioResult(id=ACTIVE, name="Kasus aktif", ok=True, plan=case.plans[0] if case.plans else None,
                                  kpi=kpi_of(r), warnings=r.warnings, seconds=time.perf_counter() - t1))
    memo: dict[str, Resolved] = {}
    wanted = ids or [s.id for s in case.scenarios]
    for sc in case.scenarios:
        if sc.id not in wanted:
            continue
        t1 = time.perf_counter()
        try:
            rs = resolve(case, sc.id, memo, time_limit=time_limit)
            r = calc(rs.case)
            out.append(ScenarioResult(
                id=sc.id, name=sc.name, base=sc.base, ok=True, plan=rs.plan, optimized=rs.optimized,
                optimize_status=rs.optimize_status, kpi=kpi_of(r), warnings=r.warnings,
                changes=[ChangeOut(path=c.path, old=c.old, new=c.new, label=c.label) for c in rs.changes],
                seconds=time.perf_counter() - t1))
        except (OverrideError, ValueError) as e:
            out.append(ScenarioResult(id=sc.id, name=sc.name, base=sc.base, ok=False, error=str(e),
                                      seconds=time.perf_counter() - t1))
    return ScenarioResponse(results=out, seconds=time.perf_counter() - t0)
