"""Mode wizard (Tahap 16a, SPEC §4.13): isian per langkah → buku sel → inti `read_book` (sama dengan import Excel).

Isian wizard = baris per sheet template (kunci kolom template v2) + nilai Parameter (jalur → nilai) + Parameter
lanjutan. Tidak ada logika pembentuk kasus di sini: `book_from_rows` hanya menata sel seperti template, `build`
memanggil `read_book`. Prefill dari kasus (`case_rows`) memakai penulis template yang sama (`write_template`).
"""

from __future__ import annotations

import io
import time
from typing import Any, Literal

from openpyxl import load_workbook
from pydantic import BaseModel, Field

from ..domain.case import Case, Plan
from ..optimizer.service import OptimizeOptions, PlanOut, optimize_case
from ..scenario.compare import Kpi, calc, kpi_of, with_plan
from .book import Book, Sheet
from .workbook import (
    CORE,
    FIRST_ROW,
    KASUS,
    LANJUTAN,
    PETUNJUK,
    TABLES,
    TARIF,
    TARIF_COLS,
    TCH,
    TCH_COLS,
    TEMPLATE_VERSION,
    TUNDA,
    TUNDA_COLS,
    Col,
    NeedsInput,
    TemplateError,
    TemplateIssue,
    TemplateQuestion,
    _daftar,
    kasus_rows,
    read_book,
    table_columns,
    write_template,
)

Row = dict[str, Any]

#: Parameter yang ditanyakan di langkah 1 (sisanya bawaan acuan, bisa diubah di mode lengkap)
WIZARD_PARAMS = ("meta.id", "meta.name", "meta.kek_name", "meta.kek_port_name", "meta.location", "horizon.years",
                 "horizon.construction_lead_years", "params.bor_max", "params.usd_rate",
                 "params.fuels[HSD].price_rp_per_l", "params.fuels[MFO].price_rp_per_l", "params.discount_rate",
                 "plans[0].waterside_mode")
#: langkah wizard → sheet yang diisi di langkah itu
STEP_SHEETS: dict[str, tuple[str, ...]] = {"kawasan": ("Fase",), "muatan": (CORE[0],), "pelabuhan": ("Pelabuhan",),
                                           "kapal": ("Kapal",), "alat": ("Alat BM",)}


class WizardRows(BaseModel):
    """Isian wizard: baris per sheet (kunci kolom template), Parameter & Parameter lanjutan (jalur → nilai)."""

    sheets: dict[str, list[Row]] = Field({}, description="nama sheet template → baris (kunci kolom → nilai sel)")
    parameters: dict[str, Any] = Field({}, description="sheet Parameter: jalur → nilai (kosong = nilai acuan)")
    advanced: dict[str, Any] = Field({}, description="sheet Parameter lanjutan: jalur → nilai (selisih terhadap acuan)")


class WizardColumn(BaseModel):
    key: str
    kind: Literal["str", "num", "int", "bool", "list"]
    unit: str = ""
    desc: str = ""
    choices: list[str] | None = Field(None, description="pilihan tetap (enum / daftar acuan)")
    ref: str | None = Field(None, description="pilihan dari sheet lain: 'Sheet!A' (id baris sheet itu)")
    required: bool = False


class WizardSheet(BaseModel):
    sheet: str
    title: str
    core: bool = Field(description="sheet inti (wajib berisi baris)")
    columns: list[WizardColumn]


class WizardParam(BaseModel):
    path: str
    value: Any = Field(description="nilai acuan")
    unit: str = ""
    desc: str = ""
    nullable: bool = True
    choices: list[str] | None = None


class LibraryItem(BaseModel):
    row: Row = Field(description="baris siap pakai (kunci kolom template)")
    sources: list[str] = Field(description="kasus contoh asal (id berkas)")


class WizardSchema(BaseModel):
    version: str
    base_id: str = Field(description="kasus acuan untuk bagian yang tidak diisi (terminal, batimetri, tarif, TCH, …)")
    sheets: list[WizardSheet]
    steps: dict[str, list[str]] = Field(description="langkah → sheet")
    parameters: list[WizardParam]
    terminals: list[dict[str, Any]] = Field(description="terminal KEK acuan: id, name, cargo_forms")
    ships: list[LibraryItem]
    equipment: list[LibraryItem]


class WizardBuildResult(BaseModel):
    case: Case | None = None
    questions: list[TemplateQuestion] = []
    issues: list[TemplateIssue] = []
    warnings: list[str] = []


def _cols(sheet: str, forms: list[str]) -> list[Col]:
    for t in TABLES:
        if t.sheet == sheet:
            return table_columns(t, forms)
    return {TCH: TCH_COLS, TARIF: TARIF_COLS, TUNDA: TUNDA_COLS}.get(sheet, [])


def book_from_rows(rows: WizardRows, base: Case) -> Book:
    """Tata isian wizard menjadi buku sel berbentuk template v2 (kepala kolom baris 1, data mulai FIRST_ROW)."""
    forms = [c.code for c in base.cargo_forms]
    book = Book([Sheet(PETUNJUK, [[None, TEMPLATE_VERSION]])])
    for name, items in rows.sheets.items():
        cols = _cols(name, forms)
        keys = [c.key for c in cols]
        keys += [k for it in items for k in it if k not in keys]  # kolom tak dikenal → dilaporkan pembaca
        sh = book.add(Sheet(name, [keys]))
        for i, it in enumerate(items):
            for j, k in enumerate(keys, 1):
                v = it.get(k)
                if v is not None and v != "":  # daftar → 'a;b' seperti sel template
                    sh.set(FIRST_ROW + i, j, ";".join(map(str, v)) if isinstance(v, list) else v)
    for name, kv in ((KASUS, rows.parameters), (LANJUTAN, rows.advanced)):
        if kv:
            sh = book.add(Sheet(name, [["jalur", "nilai"]]))
            for i, (path, v) in enumerate(kv.items()):
                sh.set(FIRST_ROW + i, 1, path)
                sh.set(FIRST_ROW + i, 2, v)
    return book


def rows_from_book(book: Book) -> WizardRows:
    """Kebalikan `book_from_rows`: buku berbentuk template → isian wizard."""
    out = WizardRows()
    tables = {t.sheet for t in TABLES} | {TCH, TARIF, TUNDA}
    for name in book.sheetnames:
        ws = book[name]
        if name in tables:
            head = [str(c.value) if c.value is not None else None for c in ws[1]]
            items: list[Row] = []
            for row in ws.iter_rows(min_row=FIRST_ROW, values_only=True):
                it = {h: v for h, v in zip(head, row, strict=False) if h and v is not None and v != ""}
                if it:
                    items.append(it)
            out.sheets[name] = items
        elif name in (KASUS, LANJUTAN):
            kv = {str(r[0]).strip(): r[1] for r in ws.iter_rows(min_row=FIRST_ROW, max_col=2, values_only=True)
                  if r[0] is not None and str(r[0]).strip()}
            if name == KASUS:
                out.parameters = kv
            else:
                out.advanced = {k: v for k, v in kv.items() if v is not None and v != ""}
    return out


def case_rows(case: Case, base: Case) -> WizardRows:
    """Prefill wizard dari kasus: penulis template yang sama dengan export Excel (`write_template`)."""
    data, _ = write_template(base, case)
    return rows_from_book(Book.from_openpyxl(load_workbook(io.BytesIO(data), data_only=True)))


def build(rows: WizardRows, base: Case, answers: dict[str, Any] | None = None) -> WizardBuildResult:
    """Isian wizard → kasus (lewat `read_book`), atau pertanyaan data kurang / galat per sheet-baris-kolom."""
    try:
        case, warnings = read_book(book_from_rows(rows, base), base, answers or {}, ask=True)
    except NeedsInput as e:
        return WizardBuildResult(questions=e.questions, warnings=e.warnings)
    except TemplateError as e:
        return WizardBuildResult(issues=e.issues)
    return WizardBuildResult(case=case, warnings=warnings)


def schema(base: Case, library: dict[str, Case]) -> WizardSchema:
    """Kolom per sheet (dari model, sumber yang sama dengan template), Parameter langkah 1, pustaka kapal & alat."""
    forms = [c.code for c in base.cargo_forms]
    lists = _daftar(base)
    sheets: list[WizardSheet] = []
    for t in TABLES:
        if t.sheet not in CORE and t.sheet != "Fase":
            continue
        cols = [WizardColumn(key=c.key, kind=c.kind, unit=c.unit, desc=c.desc,
                             choices=c.choices or (lists.get(c.ref) if c.ref and "!" not in c.ref else None),
                             ref=c.ref if c.ref and "!" in c.ref else None, required=c.required)
                for c in table_columns(t, forms)]
        sheets.append(WizardSheet(sheet=t.sheet, title=t.title, core=t.sheet in CORE, columns=cols))
    kv = {r.path: r for r in kasus_rows(base)}
    params = [WizardParam(path=p, value=kv[p].value, unit=kv[p].unit, desc=kv[p].desc, nullable=kv[p].nullable,
                          choices=kv[p].choices) for p in WIZARD_PARAMS if p in kv]
    ships: dict[str, LibraryItem] = {}
    equip: dict[str, LibraryItem] = {}
    for cid, c in library.items():
        r = case_rows(c, base)
        for store, sheet in ((ships, "Kapal"), (equip, "Alat BM")):
            for it in r.sheets.get(sheet, []):
                key = str(it.get("id"))
                if key in store:
                    store[key].sources.append(cid)
                else:
                    store[key] = LibraryItem(row=it, sources=[cid])
    return WizardSchema(version=TEMPLATE_VERSION, base_id=base.meta.id, sheets=sheets,
                        steps={k: list(v) for k, v in STEP_SHEETS.items()}, parameters=params,
                        terminals=[{"id": t.id, "name": t.name, "cargo_forms": t.cargo_forms}
                                   for t in base.kek_site.terminals],
                        ships=list(ships.values()), equipment=list(equip.values()))


# ─── Tahap 16b: Solve (hitung + optimasi) & rangkuman ──────────────────────────────────────────
class WizardSolveResult(BaseModel):
    """Hasil langkah Solve wizard: semua angka dari engine (calculate, optimize_case, kpi_of)."""

    case: Case | None = Field(None, description="kasus dengan rencana optimum sebagai plans[0]; rencana isian tetap "
                                                "tersimpan sebagai plans[1] (None bila optimasi tidak menemukan rencana)")
    status: str = Field(description="status pemecah MILP")
    proven: bool = Field(description="optimum terbukti (status Optimal dan model eksak)")
    seconds: float
    plan: PlanOut | None = Field(None, description="rencana optimum (kapal per flow, alat per terminal, mode perairan)")
    kpi: Kpi | None = Field(None, description="KPI rencana optimum (scn.kpi)")
    kpi_plan: Kpi | None = Field(None, description="KPI rencana isian wizard (None bila hasilnya belum lengkap)")
    plan_incomplete: dict[str, str] = Field({}, description="flow yang tidak terhitung pada rencana isian → alasan")
    bor_end: dict[str, float] = Field({}, description="BOR tahun terakhir per terminal, rencana optimum")
    notes: list[str] = []


def solve(case: Case, time_limit: float = 60.0) -> WizardSolveResult:
    """Langkah Solve: hitung rencana isian (bila lengkap) lalu optimasi MILP (opsi bawaan tanpa per mode & penjelasan,
    seperti skenario `optimize`); rencana optimum dihitung ulang dengan `calculate` untuk rangkuman."""
    t0 = time.perf_counter()
    base_res = calc(case)
    kpi_plan = kpi_of(base_res) if not base_res.incomplete else None
    opt = optimize_case(case, OptimizeOptions(per_mode=False, explain=False, time_limit=time_limit))
    notes = list(opt.notes)
    if base_res.incomplete:  # rencana isian tanpa kapal untuk sebagian flow: catatan baseline optimizer tidak relevan
        notes = [x for x in notes if not x.startswith("plan acuan di luar ruang keputusan")]
    out = WizardSolveResult(status=opt.status, proven=opt.proven, seconds=0.0, kpi_plan=kpi_plan,
                            plan_incomplete=dict(base_res.incomplete), notes=notes)
    if opt.plan is not None:
        ref = case.plans[0] if case.plans else Plan(id="rencana", name="Rencana", ship_by_flow={},
                                                    equipment_by_terminal={}, waterside_mode="trestle")
        ids = {p.id for p in case.plans}
        pid = next(x for x in (f"{ref.id}-optimum", *(f"{ref.id}-optimum-{i}" for i in range(2, 99))) if x not in ids)
        plan = ref.model_copy(update={
            "id": pid, "name": f"Optimum wizard ({ref.name})", "description": "Hasil optimasi MILP langkah Solve wizard.",
            "ship_by_flow": opt.plan.ship_by_flow, "ship_by_flow_phase": opt.plan.ship_by_flow_phase,
            "equipment_by_terminal": opt.plan.equipment_by_terminal, "waterside_mode": opt.plan.waterside_mode})
        solved = with_plan(case, plan)
        res = calc(solved)
        out.case = solved
        out.plan = opt.plan
        out.kpi = kpi_of(res)
        out.bor_end = {t: float(s[-1]) for t, s in res.values.get("terminal.bor", {}).items()
                       if isinstance(s, list) and s}
        if res.incomplete:
            out.notes.append("rencana optimum belum lengkap: " + "; ".join(f"{k}: {v}" for k, v in res.incomplete.items()))
    out.seconds = time.perf_counter() - t0
    return out
