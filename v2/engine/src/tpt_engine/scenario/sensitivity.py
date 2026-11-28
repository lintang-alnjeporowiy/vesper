"""Sensitivitas (tornado) — Tahap 10.

Keputusan pengguna (2026-11-28): rencana dikunci (rencana skenario basis yang terselesaikan, termasuk hasil optimasi
ulang skenario itu bila ada), rentang parameter bisa diedit. Tiap parameter = satu atau lebih jalur override dengan
mode & nilai bawah/atas yang sama; KPI dihitung dengan `calculate(..., ["agg"])` (±8 ms per titik); baris diurut menurut
rentang dampak NPV terbesar.
"""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

from ..domain.case import Case, Override, Plan
from .compare import Kpi, calc, kpi_of, resolve, with_plan
from .overrides import OverrideError, apply_to_case

KpiKey = Literal["npv", "annuity_ton", "annuity_teu", "lcu_ton", "lcu_teu"]


class SensParam(BaseModel):
    id: str
    label: str
    paths: list[str] = Field(description="jalur override (mode & nilai yang sama untuk semua)")
    mode: Literal["scale", "add", "set"]
    low: float
    high: float
    unit: str = Field("", description="satuan tampilan nilai (×, pp, %, …)")


_TARIFF = ["labuh_foreign_usd_per_gt", "labuh_domestic_rp_per_gt", "pandu_foreign_fixed_usd",
           "pandu_foreign_var_usd_per_gt", "pandu_domestic_fixed_rp", "pandu_domestic_var_rp_per_gt",
           "bm_foreign_rp_per_ton", "bm_foreign_rp_per_teu", "bm_domestic_rp_per_ton", "bm_domestic_rp_per_teu",
           "tambat_foreign_usd_per_gt_etmal[*]", "tambat_domestic_rp_per_gt_etmal[*]", "tug[*].fixed_foreign_usd",
           "tug[*].var_foreign_usd_per_gt", "tug[*].fixed_domestic_rp", "tug[*].var_domestic_rp_per_gt"]

#: parameter tornado bawaan (SPEC §7: I4, I6, I7, I9; alat & harga investasi)
DEFAULT_PARAMS: list[SensParam] = [
    SensParam(id="fuel", label="Harga BBM ±20 %", paths=["params.fuels[*].price_rp_per_l"], mode="scale", low=0.8,
              high=1.2, unit="×"),
    SensParam(id="usd", label="Kurs ±10 %", paths=["params.usd_rate"], mode="scale", low=0.9, high=1.1, unit="×"),
    SensParam(id="growth", label="Growth muatan ±1 pp", paths=["flows[*].volume.growth_rate"], mode="add", low=-0.01,
              high=0.01, unit="pp"),
    SensParam(id="discount", label="Discount rate 8–12 %", paths=["params.discount_rate"], mode="set", low=0.08,
              high=0.12),
    SensParam(id="productivity", label="Produktivitas alat B/M ±20 %",
              paths=["equipment[*].productivity[*].unload", "equipment[*].productivity[*].load"], mode="scale",
              low=0.8, high=1.2, unit="×"),
    SensParam(id="bor", label="BOR maks 0,6–0,8", paths=["params.bor_max"], mode="set", low=0.6, high=0.8),
    SensParam(id="invest_price", label="Harga satuan investasi ±20 %",
              paths=["unit_prices[*].price_rp", "equipment[*].price_usd"], mode="scale", low=0.8, high=1.2, unit="×"),
    SensParam(id="tariff", label="Tarif pelabuhan ±20 %", paths=[f"tariffs.classes[*].{f}" for f in _TARIFF],
              mode="scale", low=0.8, high=1.2, unit="×"),
]


def kpi_value(k: Kpi, key: str) -> float | None:
    if key == "npv":
        return k.npv
    grp, unit = key.split("_")
    src = k.annuity if grp == "annuity" else k.lcu
    return src.get("TEU" if unit == "teu" else "ton")


class SensRow(BaseModel):
    id: str
    label: str
    low: float
    high: float
    unit: str = ""
    kpi_low: dict[str, float | None] = {}
    kpi_high: dict[str, float | None] = {}
    delta_low_pct: dict[str, float | None] = Field({}, description="(KPI bawah − basis) / basis × 100")
    delta_high_pct: dict[str, float | None] = {}
    swing: float = Field(0.0, description="max |Δ NPV %| (urutan tornado)")
    error: str | None = None


class SensRequest(BaseModel):
    case: Case
    scenario_id: str | None = Field(None, description="skenario basis (kosong = kasus aktif, rencana plans[0])")
    params: list[SensParam] | None = Field(None, description="kosong = parameter bawaan")
    kpis: list[KpiKey] = Field(["npv", "annuity_ton", "annuity_teu"], description="KPI yang dilaporkan")
    time_limit: float = Field(60.0, gt=0, le=600)


class SensResponse(BaseModel):
    base_kpi: dict[str, float | None]
    plan: Plan | None
    rows: list[SensRow]
    defaults: list[SensParam] = Field(description="parameter bawaan (untuk UI)")
    seconds: float


def sensitivity(case: Case, scenario_id: str | None = None, params: list[SensParam] | None = None,
                kpis: list[str] | None = None, *, time_limit: float = 60.0) -> SensResponse:
    """`sens.tornado` — KPI di titik bawah & atas tiap parameter dengan rencana basis dikunci."""
    t0 = time.perf_counter()
    kpis = kpis or ["npv"]
    if scenario_id:
        rs = resolve(case, scenario_id, {}, time_limit=time_limit)
        base_case, plan = rs.case, rs.plan
    else:
        base_case, plan = case, case.plans[0] if case.plans else None
    base = kpi_of(calc(base_case))
    base_vals = {k: kpi_value(base, k) for k in kpis}
    rows: list[SensRow] = []
    for prm in params or DEFAULT_PARAMS:
        row = SensRow(id=prm.id, label=prm.label, low=prm.low, high=prm.high, unit=prm.unit)
        try:
            for side, val in (("low", prm.low), ("high", prm.high)):
                c2, _ = apply_to_case(base_case, [Override(path=p, mode=prm.mode, value=val) for p in prm.paths])
                k = kpi_of(calc(with_plan(c2, plan)))
                vals = {key: kpi_value(k, key) for key in kpis}
                pct = {key: (vals[key] / base_vals[key] - 1) * 100 if vals[key] is not None and base_vals[key] else None
                       for key in kpis}
                if side == "low":
                    row.kpi_low, row.delta_low_pct = vals, pct
                else:
                    row.kpi_high, row.delta_high_pct = vals, pct
            row.swing = max(abs(row.delta_low_pct.get("npv") or 0.0), abs(row.delta_high_pct.get("npv") or 0.0))
        except (OverrideError, ValueError) as e:
            row.error = str(e)
        rows.append(row)
    rows.sort(key=lambda r: (r.error is not None, -r.swing))
    return SensResponse(base_kpi=base_vals, plan=plan, rows=rows, defaults=DEFAULT_PARAMS,
                        seconds=time.perf_counter() - t0)
