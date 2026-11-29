"""Jejak perhitungan dalam format panjang (Tahap 11): satu baris per variabel × kunci × tahun dari `CalcResult`.

Keputusan pengguna (2026-11-29): semua variabel hasil `calculate()`, bukan hanya yang tampil di layar. Kolom
registry (nama, satuan, kind, § SPEC, ref Excel, audit) ikut agar file bisa dibaca tanpa aplikasi. CSV: pemisah
koma, titik desimal, UTF-8 dengan BOM (Excel mengenali Unicode); sheet `Jejak` di export Excel berisi baris yang sama.
"""

from __future__ import annotations

import csv
import io

from pydantic import BaseModel

from ..calc import run
from ..registry import REGISTRY

REG = {v.id: v for v in REGISTRY}
COLUMNS = ("var_id", "nama", "key", "tahun", "nilai", "satuan", "kind", "section", "excel_ref", "audit")


class TraceRow(BaseModel):
    var_id: str
    nama: str
    key: str
    tahun: int | None
    nilai: float
    satuan: str
    kind: str
    section: str
    excel_ref: str
    audit: str


def unit_for(unit: str, key: str, res: run.CalcResult) -> str:
    """Satuan ganda registry ('t | TEU', 'Rp/t | Rp/TEU') diselesaikan untuk kunci flow / kelompok satuan."""
    u = res.units.get(key) or (key if key in run.UNIT_GROUPS else None)
    if u is None or "|" not in unit:
        return unit
    left, right = (s.strip() for s in unit.split("|", 1))
    if u == "ton":
        return left
    return right if "TEU" in right else unit


def trace_rows(res: run.CalcResult) -> list[TraceRow]:
    out: list[TraceRow] = []
    for var, by_key in res.values.items():
        d = REG.get(var)
        off = res.invest_start_year if var.startswith("invest.") else 1
        base = {"var_id": var, "nama": d.label if d else var, "kind": d.kind if d else "",
                "section": d.section if d else "", "excel_ref": (d.excel_ref or "") if d else "",
                "audit": " ".join(d.audit) if d else ""}
        for key, v in by_key.items():
            unit = unit_for(d.unit if d else "", key, res)
            if isinstance(v, list):
                out += [TraceRow(**base, key=key, tahun=off + i, nilai=float(x), satuan=unit) for i, x in enumerate(v)]
            else:
                out.append(TraceRow(**base, key=key, tahun=None, nilai=float(v), satuan=unit))
    return out


def to_csv(rows: list[TraceRow]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow(["" if (x := getattr(r, c)) is None else (repr(x) if isinstance(x, float) else x) for c in COLUMNS])
    return "﻿" + buf.getvalue()
