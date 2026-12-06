"""Soal latihan per kasus contoh (Tahap 15, SPEC §4.12).

Berkas pendamping `cases/<id>.soal.json` (keputusan pengguna 2026-12-06): teks penugasan, data yang diberikan, dan
pertanyaan Bagian A (dasar: rantai manual dengan rencana kelompok) / B (lanjut: optimasi & skenario). Kunci jawaban
**tidak disimpan**: dihitung engine dari kasus asli saat diminta (`answer_key`), sehingga selalu sinkron dengan rumus.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .calc import run
from .domain.case import Case
from .registry import by_id
from .report.trace import unit_for

Part = Literal["A", "B"]
OptField = Literal["ship", "equipment", "mode", "npv", "baseline_npv", "saving", "saving_pct"]
KpiField = Literal["npv", "tc_total", "invest_total", "ships_end", "berths_end", "lcu", "annuity"]
MODE_TEXT = {"trestle": "trestle penuh", "mixed": "trestle + keruk", "dredge": "keruk"}


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnswerValue(_M):
    """Nilai variabel registry dari `calculate()` atas rencana kelompok (plan pertama kasus)."""

    kind: Literal["value"] = "value"
    var: str = Field(description="id variabel registry, mis. voyage.n_ship")
    key: str = Field(description="kunci konteks: id flow / terminal / kapal / 'total' / kelompok satuan")
    year: int | None = Field(None, ge=1, description="tahun operasi (1..T); kosong = nilai skalar")
    percent: bool = Field(False, description="tampilkan sebagai persen (rasio tanpa satuan, mis. BOR, utilisasi)")


class AnswerOptimum(_M):
    """Hasil optimasi MILP atas kasus (opsi bawaan, satu kapal per flow)."""

    kind: Literal["optimum"] = "optimum"
    field: OptField = Field(description="ship/equipment (kunci flow/terminal), mode perairan, npv, baseline_npv "
                                        "(NPV rencana kelompok), saving (= baseline − optimum), saving_pct")
    key: str | None = None


class AnswerScenario(_M):
    """KPI skenario tersimpan di kasus (`Case.scenarios`)."""

    kind: Literal["scenario"] = "scenario"
    scenario_id: str
    field: KpiField
    key: str | None = Field(None, description="kunci KPI berkamus: terminal (berths_end) / kelompok ton|TEU (lcu)")
    delta_from: str | None = Field(None, description="selisih terhadap skenario lain (id), mis. hsd20 − optimum")


Answer = Annotated[AnswerValue | AnswerOptimum | AnswerScenario, Field(discriminator="kind")]


class Question(_M):
    id: str
    part: Part
    text: str = Field(description="pertanyaan")
    answer: Answer
    hint: str | None = Field(None, description="petunjuk layar/rumus (opsional)")
    excel_note: str | None = Field(None, description="perbedaan dengan hitungan kelompok + id audit (A#)")


class Exercise(_M):
    case_id: str = Field(description="nama berkas kasus tanpa .json")
    title: str
    brief: list[str] = Field(description="teks penugasan, satu paragraf per elemen (ditulis ulang, bukan kutipan)")
    given: list[str] = Field(description="data yang diberikan (butir)")
    parts: dict[Part, str] = Field(description="judul / pengantar Bagian A dan B")
    questions: list[Question]


class KeyItem(BaseModel):
    id: str
    value: float | str | None = None
    unit: str = ""
    kind: Literal["number", "text", "rupiah", "percent"] = "number"
    audit: list[str] = Field([], description="temuan audit variabel (registry) yang memengaruhi angka")
    error: str | None = None


class ExerciseKey(BaseModel):
    case_id: str
    part: Part
    items: list[KeyItem]
    seconds: float
    source: str = Field(description="dasar perhitungan kunci (rencana kelompok / optimasi / skenario)")


def exercise_path(cases_dir: Path, case_id: str) -> Path:
    return cases_dir / f"{case_id}.soal.json"


def load_exercise(path: Path) -> Exercise:
    return Exercise.model_validate_json(path.read_text(encoding="utf-8"))


def check_exercise(ex: Exercise, case: Case) -> list[str]:
    """Galat struktur soal terhadap kasus & registry (id variabel, kunci, tahun, skenario)."""
    reg = by_id()
    errs: list[str] = []
    ids = [q.id for q in ex.questions]
    if len(set(ids)) != len(ids):
        errs.append("id pertanyaan ganda")
    keys = ({f.id for f in case.flows} | {t.id for t in case.kek_site.terminals} | {s.id for s in case.ships}
            | {"total", "site", "ton", "TEU"})
    scen = {s.id for s in case.scenarios}
    for q in ex.questions:
        a = q.answer
        if isinstance(a, AnswerValue):
            if a.var not in reg:
                errs.append(f"{q.id}: variabel '{a.var}' tidak ada di registry")
            if a.key not in keys:
                errs.append(f"{q.id}: kunci '{a.key}' tidak dikenal")
            if a.year is not None and a.year > case.horizon.years:
                errs.append(f"{q.id}: tahun {a.year} di luar horizon")
            if q.part != "A":
                errs.append(f"{q.id}: jawaban rantai manual seharusnya Bagian A")
        elif isinstance(a, AnswerOptimum):
            if a.field in ("ship", "equipment") and a.key not in keys:
                errs.append(f"{q.id}: kunci '{a.key}' tidak dikenal")
        elif a.scenario_id not in scen or (a.delta_from is not None and a.delta_from not in scen):
            errs.append(f"{q.id}: skenario tidak ada di kasus")
    return errs


def _value(case: Case, res: run.CalcResult, a: AnswerValue) -> KeyItem:
    d = by_id()[a.var]
    v = res.values.get(a.var, {}).get(a.key)
    item = KeyItem(id="", unit=unit_for(d.unit, a.key, res), audit=list(d.audit),
                   kind="percent" if a.percent else "rupiah" if d.unit.startswith("Rp") and "/" not in d.unit
                   else "number")
    if a.percent:
        item.unit = "%"
    if v is None:
        item.error = f"{a.var}[{a.key}] tidak dihitung ({res.incomplete.get(a.key, 'lihat peringatan')})"
        return item
    if isinstance(v, list):
        off = res.invest_start_year if a.var.startswith("invest.") else 1
        if a.year is None:
            item.error = "nilai berupa seri; tahun belum ditentukan"
            return item
        item.value = float(v[a.year - off])
    else:
        item.value = float(v)
    return item


def answer_key(ex: Exercise, case: Case, part: Part, *, time_limit: float = 60.0) -> ExerciseKey:
    """Kunci jawaban satu bagian, dihitung engine dari kasus (bukan disimpan)."""
    t0 = time.perf_counter()
    qs = [q for q in ex.questions if q.part == part]
    items: list[KeyItem] = []
    res = run.calculate(case) if any(isinstance(q.answer, AnswerValue) for q in qs) else None
    opt = None
    if any(isinstance(q.answer, AnswerOptimum) for q in qs):
        from .optimizer.service import OptimizeOptions, optimize_case

        opt = optimize_case(case, OptimizeOptions(per_mode=False, explain=False, time_limit=time_limit))
    scen = None
    sids = sorted({x for q in qs if isinstance(q.answer, AnswerScenario)
                   for x in (q.answer.scenario_id, q.answer.delta_from) if x})
    if sids:
        from .scenario.compare import evaluate_scenarios

        scen = {r.id: r for r in evaluate_scenarios(case, sids, include_active=False, time_limit=time_limit).results}
    ships = {s.id: s.name for s in case.ships}
    equip = {e.id: e.name for e in case.equipment}
    for q in qs:
        a = q.answer
        if isinstance(a, AnswerValue):
            assert res is not None
            it = _value(case, res, a)
        elif isinstance(a, AnswerOptimum):
            assert opt is not None
            it = KeyItem(id="")
            if opt.plan is None or opt.npv is None:
                it.error = f"optimasi tidak menemukan rencana ({opt.status})"
            elif a.field == "ship":
                it.value, it.kind = ships.get(opt.plan.ship_by_flow.get(a.key or ""), None), "text"
            elif a.field == "equipment":
                it.value, it.kind = equip.get(opt.plan.equipment_by_terminal.get(a.key or ""), None), "text"
            elif a.field == "mode":
                it.value, it.kind = MODE_TEXT[opt.plan.waterside_mode], "text"
            elif a.field == "npv":
                it.value, it.kind, it.unit = opt.npv, "rupiah", "Rp"
            elif opt.baseline_npv is None:
                it.error = "NPV rencana kelompok tidak tersedia"
            elif a.field == "baseline_npv":
                it.value, it.kind, it.unit = opt.baseline_npv, "rupiah", "Rp"
            elif a.field == "saving":
                it.value, it.kind, it.unit = opt.baseline_npv - opt.npv, "rupiah", "Rp"
            else:
                it.value, it.kind, it.unit = (opt.baseline_npv - opt.npv) / opt.baseline_npv, "percent", "%"
            if it.value is None and it.error is None:
                it.error = f"tidak ada hasil untuk '{a.key}'"
        else:
            assert scen is not None
            it = _kpi(scen, a)
        it.id = q.id
        items.append(it)
    src = {"A": "calculate() atas rencana kelompok (plan pertama kasus)",
           "B": "optimasi MILP (opsi bawaan, satu kapal per flow) & skenario tersimpan di kasus"}[part]
    return ExerciseKey(case_id=ex.case_id, part=part, items=items, seconds=time.perf_counter() - t0, source=src)


def _kpi(scen: dict, a: AnswerScenario) -> KeyItem:
    unit = {"npv": "Rp", "tc_total": "Rp", "invest_total": "Rp", "ships_end": "kapal", "berths_end": "tambatan",
            "lcu": "Rp/t" if a.key == "ton" else "Rp/TEU", "annuity": "Rp/t" if a.key == "ton" else "Rp/TEU"}[a.field]
    kind: Literal["number", "rupiah"] = "rupiah" if unit == "Rp" else "number"

    def get(sid: str) -> float | None:
        r = scen.get(sid)
        if r is None or not r.ok or r.kpi is None:
            return None
        v = getattr(r.kpi, a.field)
        return v.get(a.key) if isinstance(v, dict) else v

    v = get(a.scenario_id)
    if a.delta_from is not None and v is not None:
        b = get(a.delta_from)
        v = None if b is None else v - b
    if v is None:
        return KeyItem(id="", unit=unit, kind=kind, error="skenario tidak terhitung")
    return KeyItem(id="", value=float(v), unit=unit, kind=kind)
