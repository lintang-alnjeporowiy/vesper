"""Export Excel hasil (Tahap 11): rangkuman per fase, seri tahunan, skenario, asumsi & audit, jejak.

Keputusan pengguna (2026-11-29): dibuat di engine (openpyxl), isinya nilai (bukan rumus) dengan kolom satuan, id
variabel registry, dan ref Excel K15; lembar `Skenario` ikut bila hasil layar 11 (KPI berdampingan / tornado) dikirim.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..calc import run
from ..domain.case import Case
from ..registry import REGISTRY
from ..scenario.compare import Kpi
from .summary import MODE_LABEL, Context, Summary
from .trace import COLUMNS, trace_rows, unit_for

REG = {v.id: v for v in REGISTRY}
BOLD = Font(bold=True)
HEAD = PatternFill("solid", fgColor="EDEDED")
NUM = "#,##0.00"
SHEETS = ("Rangkuman", "Armada", "Biaya", "Investasi", "Skenario", "Asumsi & audit", "Jejak")

#: KPI pembanding (urutan = tabel layar 11)
KPI_ROWS: list[tuple[str, str, str]] = [
    ("NPV biaya total", "npv", "Rp"), ("Σ TC nominal", "tc_total", "Rp"), ("Anuitas Rp/t", "annuity.ton", "Rp/t"),
    ("Anuitas Rp/TEU", "annuity.TEU", "Rp/TEU"), ("Levelized Rp/t", "lcu.ton", "Rp/t"),
    ("Levelized Rp/TEU", "lcu.TEU", "Rp/TEU"), ("Investasi awal (sebelum th 1)", "invest_initial", "Rp"),
    ("Investasi total (nominal)", "invest_total", "Rp"), ("Σ beban modal", "capital_total", "Rp"),
    ("Σ kapasitas menganggur", "idle_total", "Rp"), ("Total kapal tahun terakhir", "ships_end", "unit"),
    ("Tambatan per terminal, th terakhir", "berths_end", "unit"), ("Mode perairan", "waterside_mode", ""),
]


def kpi_cell(k: Kpi, path: str) -> float | str | None:
    if "." in path:
        grp, unit = path.split(".")
        return getattr(k, grp).get(unit)
    v = getattr(k, path)
    if isinstance(v, dict):
        return " / ".join(f"{t} {n:g}" for t, n in v.items())
    if path == "waterside_mode":
        return MODE_LABEL.get(v, v)
    return v


def _header(ws: Worksheet, row: int, values: list) -> None:
    for j, v in enumerate(values, 1):
        c = ws.cell(row, j, v)
        c.font, c.fill = BOLD, HEAD


def _widths(ws: Worksheet, widths: dict[int, float]) -> None:
    for j, w in widths.items():
        ws.column_dimensions[get_column_letter(j)].width = w


def _put(ws: Worksheet, row: int, col: int, v: float | str | None) -> None:
    c = ws.cell(row, col, v)
    if isinstance(v, float | int) and not isinstance(v, bool):
        c.number_format = NUM


def _rangkuman(ws: Worksheet, s: Summary) -> None:
    ws["A1"] = f"Rangkuman · {s.case_name}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = (f"Rencana: {s.plan_name or '–'} · dibuat {s.generated} · Vesper (engine v2). Nilai fase = tahun "
                "terakhir fase (keadaan) atau Σ dalam fase (biaya, investasi).")
    head = ["Uraian", "Satuan", *[f"{p.name.capitalize()} (th {p.start_year}–{p.end_year})" for p in s.phases],
            "Total / nilai", "Variabel", "Kunci", "Audit"]
    r = 4
    for b in s.blocks:
        ws.cell(r, 1, b.title).font = Font(bold=True, size=12)
        r += 1
        _header(ws, r, head)
        r += 1
        for row in b.rows:
            _put(ws, r, 1, row.label)
            _put(ws, r, 2, row.unit)
            for j, v in enumerate(row.values):
                _put(ws, r, 3 + j, v)
            n = 3 + len(s.phases)
            _put(ws, r, n, row.total if row.agg in ("sum", "value") else None)
            _put(ws, r, n + 1, row.var)
            _put(ws, r, n + 2, row.key)
            _put(ws, r, n + 3, " ".join(row.audit))
            r += 1
        if b.note:
            ws.cell(r, 1, b.note).font = Font(italic=True, color="666666")
            r += 1
        r += 1
    _widths(ws, {1: 58, 2: 14, **{3 + j: 20 for j in range(len(s.phases) + 1)}, 4 + len(s.phases): 22,
                 5 + len(s.phases): 14, 6 + len(s.phases): 12})
    ws.freeze_panes = "B4"


def _series(ws: Worksheet, x: Context, title: str, specs: list[tuple[str, list[str] | None]]) -> None:
    """Seri tahunan: satu baris per variabel × kunci, kolom tahun (investasi sejak tahun bangun pertama)."""
    res = x.res
    first = min(x.offset(v) for v, _ in specs)
    years = list(range(first, x.case.horizon.years + 1))
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=14)
    _header(ws, 3, ["Variabel", "Uraian", "Kunci", "Satuan", *[f"th {y}" for y in years]])
    r = 4
    for var, keys in specs:
        d = REG.get(var)
        for k in keys if keys is not None else list(res.values.get(var, {})):
            v = res.values.get(var, {}).get(k)
            if v is None:
                continue
            _put(ws, r, 1, var)
            _put(ws, r, 2, f"{d.label if d else var} · {x.label(k)}")
            _put(ws, r, 3, k)
            _put(ws, r, 4, unit_for(d.unit if d else "", k, res))
            seq = v if isinstance(v, list) else [v]
            off = x.offset(var) if isinstance(v, list) else first
            for i, val in enumerate(seq):
                _put(ws, r, 5 + off - first + i, val)
            r += 1
    _widths(ws, {1: 24, 2: 56, 3: 14, 4: 12, **{5 + j: 16 for j in range(len(years))}})
    ws.freeze_panes = "E4"


def _ships(ws: Worksheet, x: Context) -> None:
    """Kapal terpilih per flow per tahun di bawah seri armada."""
    r = ws.max_row + 2
    ws.cell(r, 1, "Kapal terpilih per tahun").font = BOLD
    r += 1
    years = x.case.horizon.years
    phase = run.phase_of_year(x.case)
    for f in x.case.flows:
        ph = x.res.ship_by_flow_phase.get(f.id)
        _put(ws, r, 1, "dv.ship_phase" if ph else "dv.ship")
        _put(ws, r, 2, x.label(f.id))
        _put(ws, r, 3, f.id)
        for y in range(1, years + 1):
            sid = ph[phase[y - 1]] if ph else x.res.ship_by_flow.get(f.id, "–")
            _put(ws, r, 4 + y, x.label(sid))
        r += 1


def _scenarios(ws: Worksheet, s: Summary) -> None:
    ws["A1"] = "Skenario & sensitivitas (hasil terakhir layar 11)"
    ws["A1"].font = Font(bold=True, size=14)
    r = 3
    if s.scenarios:
        res = [x for x in s.scenarios.results if x.ok and x.kpi]
        _header(ws, r, ["KPI", "Satuan", *[x.name for x in res]])
        r += 1
        for label, path, unit in KPI_ROWS:
            _put(ws, r, 1, label)
            _put(ws, r, 2, unit)
            for j, x in enumerate(res):
                _put(ws, r, 3 + j, kpi_cell(x.kpi, path))  # type: ignore[arg-type]
            r += 1
        for x in s.scenarios.results:
            if not x.ok:
                _put(ws, r, 1, f"{x.name}: gagal — {x.error}")
                r += 1
        r += 1
    else:
        ws.cell(r, 1, "Perbandingan skenario belum dihitung di layar 11.").font = Font(italic=True)
        r += 2
    if s.sensitivity:
        sens = s.sensitivity
        keys = list(sens.base_kpi)
        ws.cell(r, 1, "Tornado (rencana basis dikunci)").font = BOLD
        r += 1
        _header(ws, r, ["Parameter", "Bawah", "Atas", *[f"Δ {k} bawah %" for k in keys],
                        *[f"Δ {k} atas %" for k in keys], "Galat"])
        r += 1
        for row in sens.rows:
            vals = [row.label, row.low, row.high, *[row.delta_low_pct.get(k) for k in keys],
                    *[row.delta_high_pct.get(k) for k in keys], row.error]
            for j, v in enumerate(vals, 1):
                _put(ws, r, j, v)
            r += 1
        _put(ws, r, 1, "KPI basis")
        for j, k in enumerate(keys):
            _put(ws, r, 4 + j, sens.base_kpi[k])
    else:
        ws.cell(r, 1, "Tornado belum dihitung di layar 11.").font = Font(italic=True)
    _widths(ws, {1: 40, 2: 14, **{3 + j: 20 for j in range(10)}})


def _audit(ws: Worksheet, s: Summary) -> None:
    ws["A1"] = "Asumsi & selisih vs Excel K15"
    ws["A1"].font = Font(bold=True, size=14)
    _header(ws, 3, ["ID audit", "Perilaku v2 vs Excel", "Variabel rangkuman terdampak"])
    r = 4
    for a in s.audit:
        _put(ws, r, 1, a.id)
        _put(ws, r, 2, a.text)
        _put(ws, r, 3, ", ".join(a.vars))
        ws.cell(r, 2).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    r += 1
    _header(ws, r, ["ID asumsi", "Topik", "Keterangan", "Status"])
    r += 1
    for a in s.assumptions:
        for j, v in enumerate((a.id, a.topic, a.text, a.status), 1):
            _put(ws, r, j, v)
        ws.cell(r, 3).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    _widths(ws, {1: 12, 2: 90, 3: 70, 4: 18})


def _trace(ws: Worksheet, res: run.CalcResult) -> None:
    _header(ws, 1, list(COLUMNS))
    for i, row in enumerate(trace_rows(res), 2):
        for j, c in enumerate(COLUMNS, 1):
            ws.cell(i, j, getattr(row, c))
    _widths(ws, {1: 26, 2: 40, 3: 16, 4: 8, 5: 18, 6: 14, 7: 10, 8: 8, 9: 28, 10: 12})
    ws.freeze_panes = "A2"


def workbook(case: Case, res: run.CalcResult, s: Summary) -> bytes:
    """Workbook export (bytes .xlsx)."""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEETS[0]
    _rangkuman(ws, s)
    x = Context(case, res)
    flows = [f.id for f in case.flows]
    _series(wb.create_sheet(SHEETS[1]), x, "Armada per flow per tahun",
            [("cargo.demand_unit", flows), ("voyage.freq", flows), ("voyage.n_ship", flows), ("voyage.rtd", flows),
             ("voyage.utilization", flows)])
    _ships(wb[SHEETS[1]], x)
    _series(wb.create_sheet(SHEETS[2]), x, "Biaya pelayaran & terminal per tahun (nominal)",
            [("shipcost.total", flows), ("shipcost.unit", flows), ("agg.shared", flows), ("agg.flow_cost", flows),
             ("agg.capital", None), ("agg.om", None), ("agg.idle", None), ("agg.tc", None), ("agg.uc", None)])
    _series(wb.create_sheet(SHEETS[3]), x, "Jadwal investasi (nominal, tahun bangun)",
            [(v, None) for v in ("invest.berth", "invest.handling", "invest.waterside", "invest.storage",
                                 "invest.pipeline", "invest.yard_equipment", "invest.total")])
    _scenarios(wb.create_sheet(SHEETS[4]), s)
    _audit(wb.create_sheet(SHEETS[5]), s)
    _trace(wb.create_sheet(SHEETS[6]), res)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
