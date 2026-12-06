"""Template Excel standar Vesper (Tahap 12a; versi 2 Tahap 14b, SPEC §4.11).

Versi 2 (keputusan pengguna 2026-12-05): 4 sheet inti — `Tenant & muatan` (satu baris = satu flow; tenant & komoditas
dibentuk dari namanya), `Pelabuhan`, `Kapal`, `Alat BM` — + sheet `Parameter` (kunci–nilai, semua bernilai bawaan).
Sheet lain opsional; kosong / tidak ada = acuan (Terminal KEK, Batimetri, Fase, Tarif, TCH) atau tidak ada (Komoditas,
Asumsi). Import bertanya: sel kosong yang wajib atau yang punya nilai usulan dikumpulkan sebagai `TemplateQuestion`
(`read_template(..., ask=True)` → `NeedsInput`); jawaban (`answers`, id → nilai) diisikan ke sel lalu dibaca ulang.
Versi 1 ditolak (keputusan pengguna: ganti total).

Catatan versi 1 (Tahap 12a):

Keputusan pengguna (2026-11-29): format input Excel yang sama untuk semua kelompok, sederhana — bukan pemetaan sel
per workbook mahasiswa. Sheet tabel (satu baris = satu elemen) untuk data yang biasanya berbeda per kasus: fase,
tenant, komoditas, muatan, pelabuhan (+ jarak → rute bolak-balik otomatis), kapal, alat B/M, terminal KEK, batimetri,
asumsi. Sheet `Kasus` = daftar kunci–nilai (jalur field) untuk identitas, horizon, parameter global, tapak, penyimpanan,
rencana. Bagian lain (tarif, TCH & tipe kapal, BBM per pita, aturan alat, alat lapangan, harga satuan) diambil dari
kasus acuan (K15) kecuali diubah di sheet `Parameter lanjutan` (jalur | nilai, bahasa override skenario). Skenario &
rencana selain plans[0] tidak ada di template (pakai JSON).

Kepala kolom dibuat otomatis dari model `Case` (kunci field di baris 1, satuan & keterangan di baris 2, data mulai
baris 3), jadi template selalu selaras dengan skema. Round trip: `read(write(case))` → kasus yang hasil `calculate()`-
nya sama (refs Excel tidak ikut).
"""

from __future__ import annotations

import io
import re
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Literal, get_args, get_origin

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel, Field, ValidationError

from ..domain import case as m
from ..domain.case import Case, Override
from ..scenario.overrides import KEYS, OverrideError, apply_overrides
from .book import Book
from .book import col_letter as get_column_letter

TEMPLATE_VERSION = "vesper-template-2"
OLD_VERSIONS = ("vesper-template-1",)
KEK = "KEK"
FIRST_ROW = 3
PETUNJUK, KASUS, LANJUTAN, DAFTAR = "Petunjuk", "Parameter", "Parameter lanjutan", "Daftar"
FLOW = "Tenant & muatan"
HEAD = PatternFill("solid", fgColor="EDEDED")
INPUT = PatternFill("solid", fgColor="EAF6F8")
GREY = Font(italic=True, color="666666", size=9)
#: bagian Case yang ditulis sebagai baris kunci–nilai di sheet Kasus (skalar saja; list/dict → acuan / lanjutan)
KASUS_SECTIONS = ("meta", "horizon", "params", "kek_site", "storage")
#: tabel yang tetap diisi dari acuan pada template kosong (fase PM 51/2015 berlaku umum)
PREFILL = {"Fase"}
#: sheet inti: wajib ada dan berisi minimal satu baris (Tahap 14b)
CORE = (FLOW, "Pelabuhan", "Kapal", "Alat BM")
NONEMPTY = CORE
#: sheet opsional yang kosong / tidak ada memakai acuan; Komoditas & Asumsi kosong = tidak ada
ACUAN_IF_EMPTY = ("Terminal KEK", "Batimetri", "Fase")
#: kolom tambahan sheet Tenant & muatan (tenant & komoditas dibentuk dari nama; id boleh kosong)
FLOW_TENANT = ("tenant.name", "tenant.sector")
FLOW_COMMODITY = ("commodity.name", "commodity.density_t_m3", "commodity.stowage_factor_m3_t")
EXTRA_KEYS = {"port_id", "kapal_rencana", "kapal_per_fase", "alat_rencana", "jarak_nm", "max_per_berth",
              *FLOW_TENANT, *FLOW_COMMODITY}


class TemplateIssue(BaseModel):
    sheet: str
    row: int | None = None
    column: str | None = None
    msg: str


def _loc(i: TemplateIssue) -> str:
    return f"!{i.column or ''}{i.row}" if i.row else ""


class TemplateError(ValueError):
    def __init__(self, issues: list[TemplateIssue]):
        super().__init__("; ".join(f"{i.sheet}{_loc(i)}: {i.msg}" for i in issues))
        self.issues = issues


@dataclass
class Col:
    key: str
    kind: Literal["str", "num", "int", "bool", "list"] = "str"
    unit: str = ""
    desc: str = ""
    choices: list[str] | None = None
    ref: str | None = None  # sumber daftar pilihan: "Sheet!A" atau nama daftar di sheet Daftar
    required: bool = False


@dataclass
class Table:
    sheet: str
    path: tuple[str, ...]
    model: type[BaseModel]
    title: str
    drop: set[str] = field(default_factory=set)
    extra: list[Col] = field(default_factory=list)
    refs: dict[str, str] = field(default_factory=dict)
    optional_cols: set[str] = field(default_factory=set)  # kolom model yang boleh kosong di template (diisi otomatis)


TABLES: list[Table] = [
    Table(FLOW, ("flows",), m.CargoFlow,
          "Satu baris = satu aliran muatan: tenant, komoditas, arah, pelabuhan asal/tujuan, volume (independen: "
          "start_year, initial, maximum, growth_rate; atau rasio flow lain: basis_flow_id, ratio), kapal rencana",
          drop={"route_id"}, optional_cols={"tenant_id", "commodity_id"},
          extra=[Col("tenant.name", desc="nama tenant (tenant dibentuk dari nama ini)", required=True),
                 Col("tenant.sector", desc="sektor tenant (opsional)"),
                 Col("commodity.name", desc="nama komoditas (komoditas dibentuk dari nama ini)", required=True),
                 Col("commodity.density_t_m3", "num", "t/m³", "massa jenis komoditas (curah / GC: payload volume & "
                     "penyimpanan)"),
                 Col("commodity.stowage_factor_m3_t", "num", "m³/t", "stowage factor (opsional, ganti massa jenis)"),
                 Col("port_id", desc="pelabuhan asal (inbound) / tujuan (outbound); rute bolak-balik dibuat otomatis",
                     ref="Pelabuhan!A", required=True),
                 Col("kapal_rencana", desc="kapal rencana (plans[0]) untuk seluruh horizon; kosong = dipilih optimizer",
                     ref="Kapal!A"),
                 Col("kapal_per_fase", "list", desc="opsi: kapal per fase dipisah ';' (menggantikan kapal_rencana)")],
          refs={"cargo_form": "bentuk_muatan", "volume.basis_flow_id": f"'{FLOW}'!A"}),
    Table("Pelabuhan", ("ports",), m.ExternalPort, "Pelabuhan asal/tujuan; jarak ke KEK (NM) membentuk rute bolak-balik",
          extra=[Col("jarak_nm", "num", "NM", "jarak pelabuhan ↔ KEK", required=True)],
          refs={"tariff_class": "kelas_tarif"}),
    Table("Kapal", ("ships",), m.Ship, "Kandidat kapal", refs={"ship_type": "tipe_kapal"}),
    Table("Alat BM", ("equipment",), m.Equipment, "Alat bongkar muat KEK; productivity.<bentuk>.* per bentuk muatan",
          refs={"terminal_id": "Terminal KEK!A"}),
    # ── opsional ──
    Table("Komoditas", ("commodities",), m.Commodity, "OPSIONAL: rincian komoditas (kemasan petikemas packaging.*, "
          "catatan); baris dengan id sama menimpa nilai dari sheet Tenant & muatan", refs={"cargo_form": "bentuk_muatan"}),
    Table("Terminal KEK", ("kek_site", "terminals"), m.KekTerminal, "OPSIONAL (kosong = acuan): terminal/dermaga KEK",
          extra=[Col("alat_rencana", desc="alat B/M rencana (plans[0])", ref="Alat BM!A"),
                 Col("max_per_berth", "int", "unit", "batas alat B/M per tambatan (equipment_rules.max_per_berth)")],
          refs={"berth_price_key": "harga_satuan"}),
    Table("Batimetri", ("kek_site", "bathymetry"), m.BathyPoint, "OPSIONAL (kosong = acuan): profil kedalaman tegak "
          "lurus pantai di tapak KEK"),
    Table("Fase", ("horizon", "phases"), m.Phase, "OPSIONAL (kosong = acuan): tahap horizon (urut tahun mulai)"),
    Table("Asumsi", ("assumptions",), m.Assumption, "OPSIONAL: asumsi & celah data kasus"),
]

#: sheet opsional titik tarif charter (Tahap 12b): baris = satu titik `ship_types[tipe].tch_points`; tipe kapal yang
#: muncul menggantikan titik acuan tipe itu, tipe lain tetap acuan; sheet tidak ada / kosong = acuan
TCH = "TCH"
TCH_COLS = [Col("ship_type", desc="kode tipe kapal (sheet Daftar)", ref="tipe_kapal", required=True),
            Col("label", desc="kelas ukuran, mis. Handysize"),
            Col("size", "num", desc="ukuran untuk regresi: DWT, atau TEU bila tipe berbasis TEU", required=True),
            Col("usd_per_day", "num", "USD/hari", "tarif charter pasar", required=True),
            Col("note")]

#: sheet opsional buku tarif (Tahap 12c): `Tarif` = satu baris per kelas tarif, `Tarif tunda` = satu baris per
#: (kelas, rentang GT). Bila `Tarif` berisi baris, seluruh kelas acuan diganti; rentang GT tunda = rentang yang muncul
#: di `Tarif tunda` (setiap kelas wajib punya semua rentang). Sheet tidak ada / kosong = acuan.
TARIF, TUNDA = "Tarif", "Tarif tunda"
_T = "tariff_class"
TARIF_COLS = [Col(_T, desc="kode kelas tarif (dirujuk Pelabuhan.tariff_class)", required=True),
              Col("labuh_domestic_rp_per_gt", "num", "Rp/GT/kunjungan", "labuh dalam negeri", required=True),
              Col("labuh_foreign_usd_per_gt", "num", "USD/GT/kunjungan", "labuh luar negeri", required=True),
              Col("pandu_domestic_fixed_rp", "num", "Rp/gerakan", "pandu DN tetap", required=True),
              Col("pandu_domestic_var_rp_per_gt", "num", "Rp/GT/gerakan", "pandu DN variabel", required=True),
              Col("pandu_foreign_fixed_usd", "num", "USD/gerakan", "pandu LN tetap", required=True),
              Col("pandu_foreign_var_usd_per_gt", "num", "USD/GT/gerakan", "pandu LN variabel", required=True),
              Col("tambat_domestic_rp_per_gt_etmal.beton", "num", "Rp/GT/etmal", "tambat DN dermaga beton", required=True),
              Col("tambat_domestic_rp_per_gt_etmal.dolphin", "num", "Rp/GT/etmal", "tambat DN dolphin/pelampung",
                  required=True),
              Col("tambat_foreign_usd_per_gt_etmal.beton", "num", "USD/GT/etmal", "tambat LN dermaga beton", required=True),
              Col("tambat_foreign_usd_per_gt_etmal.dolphin", "num", "USD/GT/etmal", "tambat LN dolphin/pelampung",
                  required=True),
              Col("bm_domestic_rp_per_ton", "num", "Rp/ton", "B/M dalam negeri", required=True),
              Col("bm_domestic_rp_per_teu", "num", "Rp/TEU", "B/M petikemas dalam negeri"),
              Col("bm_foreign_rp_per_ton", "num", "Rp/ton", "B/M luar negeri", required=True),
              Col("bm_foreign_rp_per_teu", "num", "Rp/TEU", "B/M petikemas luar negeri"),
              Col("note")]
TUNDA_COLS = [Col(_T, desc="kode kelas tarif (sheet Tarif)", ref="Tarif!A", required=True),
              Col("gt_min", "num", "GT", "batas bawah rentang GT", required=True),
              Col("gt_max", "num", "GT", "batas atas (kosong = tanpa batas)"),
              Col("fixed_domestic_rp", "num", "Rp/gerakan", "tunda DN tetap", required=True),
              Col("var_domestic_rp_per_gt", "num", "Rp/GT/gerakan", "tunda DN variabel", required=True),
              Col("fixed_foreign_usd", "num", "USD/gerakan", "tunda LN tetap", required=True),
              Col("var_foreign_usd_per_gt", "num", "USD/GT/gerakan", "tunda LN variabel", required=True)]


# ─── metadata kolom dari model ──────────────────────────────────────────────────────────────────
def _strip_optional(ann: Any) -> Any:
    if get_origin(ann) in (typing.Union, types.UnionType):
        args = [a for a in get_args(ann) if a is not type(None)]
        return args[0] if len(args) == 1 else ann
    if get_origin(ann) is typing.Annotated:
        return _strip_optional(get_args(ann)[0])
    return ann


def _models_of(ann: Any) -> list[type[BaseModel]]:
    ann = _strip_optional(ann)
    if get_origin(ann) is typing.Annotated:
        ann = get_args(ann)[0]
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return [ann]
    if get_origin(ann) in (typing.Union, types.UnionType):
        return [a for a in get_args(ann) if isinstance(a, type) and issubclass(a, BaseModel)]
    return []


def _kind(ann: Any) -> tuple[str, list[str] | None]:
    ann = _strip_optional(ann)
    if get_origin(ann) is Literal:
        return "str", [str(a) for a in get_args(ann)]
    if get_origin(ann) is list:
        return "list", None
    if ann is bool:
        return "bool", None
    if ann is int:
        return "int", None
    if ann is float:
        return "num", None
    return "str", None


def columns(model: type[BaseModel], forms: list[str], prefix: str = "", required: bool = True) -> list[Col]:
    """Kolom datar (kunci bertitik) untuk satu elemen tabel."""
    out: list[Col] = []
    for name, f in model.model_fields.items():
        if name == "refs" or (name == "note" and prefix):  # catatan hanya di tingkat baris
            continue
        key = f"{prefix}{name}"
        subs = _models_of(f.annotation)
        if subs:
            for sub in subs:
                for c in columns(sub, forms, f"{key}.", required and f.is_required() and len(subs) == 1):
                    if all(c.key != o.key for o in out):
                        out.append(c)
            continue
        ann = _strip_optional(f.annotation)
        if get_origin(ann) is dict:
            vals = _models_of(get_args(ann)[1])
            if vals:
                for code in forms:
                    out += columns(vals[0], forms, f"{key}.{code}.", False)
            continue
        kind, choices = _kind(f.annotation)
        unit = (f.json_schema_extra or {}).get("unit", "") if isinstance(f.json_schema_extra, dict) else ""
        out.append(Col(key, kind, str(unit or ""), f.description or "", choices, None,
                       required and f.is_required() and name != "mode"))
    notes = [c for c in out if c.key.endswith("note")]
    return [c for c in out if not c.key.endswith("note")] + notes


def table_columns(t: Table, forms: list[str]) -> list[Col]:
    cols = [c for c in columns(t.model, forms) if c.key not in t.drop]
    for c in cols:
        c.ref = t.refs.get(c.key, c.ref)
        if c.key in t.optional_cols:
            c.required = False
    return cols[:1] + t.extra + cols[1:] if t.extra and cols and cols[0].key == "id" else cols + t.extra


# ─── akses dict bertitik ────────────────────────────────────────────────────────────────────────
def _get(d: Any, key: str) -> Any:
    for part in key.split("."):
        if not isinstance(d, dict) or part not in d:
            return None
        d = d[part]
    return d


def _set(d: dict, key: str, value: Any) -> None:
    parts = key.split(".")
    for part in parts[:-1]:
        d = d.setdefault(part, {})
    d[parts[-1]] = value


def _at(data: dict, path: tuple[str, ...]) -> Any:
    for p in path:
        data = data[p]
    return data


def _cell_out(v: Any, c: Col) -> Any:
    if v is None:
        return None
    if c.kind == "list" or isinstance(v, list):
        return ";".join(str(x) for x in v)
    return v


def _cell_in(v: Any, c: Col) -> Any:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if c.kind == "list":
        return [s.strip() for s in str(v).split(";") if s.strip()]
    if c.kind == "str" and isinstance(v, float | int) and not isinstance(v, bool):
        return str(int(v)) if float(v).is_integer() else str(v)
    if isinstance(v, str):
        v = v.strip()
        if c.kind in ("num", "int"):
            try:
                return float(v.replace(",", ".")) if c.kind == "num" else int(float(v.replace(",", ".")))
            except ValueError:
                return v  # biar validasi model yang melapor
        if c.kind == "bool":
            return v.lower() in ("ya", "true", "1", "y", "benar")
    return v


# ─── baris kunci–nilai sheet Kasus ──────────────────────────────────────────────────────────────
@dataclass
class KvRow:
    path: str
    value: Any
    unit: str = ""
    desc: str = ""
    nullable: bool = True
    choices: list[str] | None = None


def _kv_rows(model: type[BaseModel], data: dict, prefix: str) -> list[KvRow]:
    out: list[KvRow] = []
    for name, f in model.model_fields.items():
        if name in ("refs", "note"):
            continue
        v = data.get(name)
        path = f"{prefix}{name}"
        subs = _models_of(f.annotation)
        ann = _strip_optional(f.annotation)
        if subs and isinstance(v, dict):
            out += _kv_rows(subs[0], v, f"{path}.")
        elif get_origin(ann) is list:
            items = _models_of(get_args(ann)[0]) if get_args(ann) else []
            if items and v and all(isinstance(x, dict) for x in v):
                key = next((k for k in KEYS if all(k in x for x in v)), None)
                if key and path.startswith("params.fuels"):  # BBM: harga & massa jenis per kode
                    for x in v:
                        out += _kv_rows(items[0], x, f"{path}[{x[key]}].")
        elif get_origin(ann) is dict:
            continue
        else:
            kind, choices = _kind(f.annotation)
            unit = (f.json_schema_extra or {}).get("unit", "") if isinstance(f.json_schema_extra, dict) else ""
            nullable = type(None) in get_args(f.annotation) if get_origin(f.annotation) in (
                typing.Union, types.UnionType) else False
            out.append(KvRow(path, v, str(unit or ""), f.description or "", nullable, choices))
    return out


def kasus_rows(case: Case) -> list[KvRow]:
    data = case.model_dump(mode="json")
    rows: list[KvRow] = []
    for sec in KASUS_SECTIONS:
        f = Case.model_fields[sec]
        rows += [r for r in _kv_rows(_models_of(f.annotation)[0], data[sec], f"{sec}.")
                 if not r.path.startswith(("kek_site.terminals", "kek_site.bathymetry", "horizon.phases"))]
    if case.plans:
        rows += [r for r in _kv_rows(m.Plan, data["plans"][0], "plans[0].")
                 if r.path.split(".")[-1] in ("id", "name", "description", "waterside_mode", "trestle_fraction",
                                               "staging")]
    return rows


# ─── selisih bagian non-template terhadap acuan (untuk export) ──────────────────────────────────
TEMPLATE_PATHS = {"meta", "horizon", "flows", "tenants", "commodities", "ports", "routes", "ships", "equipment",
                  "plans", "scenarios", "assumptions", "schema_version"}


def _diff(a: Any, b: Any, path: str, rows: list[tuple[str, Any]], warn: list[str]) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k in ("refs", "note"):
                continue
            if k not in b:
                warn.append(f"{path}.{k}: tidak ada di acuan")
                continue
            _diff(a[k], b[k], f"{path}.{k}" if path else k, rows, warn)
        return
    if isinstance(a, list) and isinstance(b, list):
        if a == b:
            return
        key = next((k for k in KEYS if a and b and all(isinstance(x, dict) and k in x for x in a + b)), None)
        if key and {x[key] for x in a} == {x[key] for x in b}:
            bk = {x[key]: x for x in b}
            for x in a:
                _diff(x, bk[x[key]], f"{path}[{x[key]}]", rows, warn)
        elif len(a) == len(b) and all(isinstance(x, dict) for x in a + b):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                _diff(x, y, f"{path}[{i}]", rows, warn)
        else:
            warn.append(f"{path}: daftar berbeda dari acuan (jumlah/kunci elemen) — tidak terwakili template, pakai JSON")
        return
    if a != b:
        rows.append((path, a))


def lanjutan_rows(case: Case, base: Case) -> tuple[list[tuple[str, Any]], list[str]]:
    a, b = case.model_dump(mode="json"), base.model_dump(mode="json")
    rows: list[tuple[str, Any]] = []
    warn: list[str] = []
    kasus = {r.path for r in kasus_rows(case)}
    for sec in a:
        if sec in TEMPLATE_PATHS:
            continue
        sub_rows: list[tuple[str, Any]] = []
        if sec == "kek_site":
            ka = {k: v for k, v in a[sec].items() if k not in ("terminals", "bathymetry")}
            kb = {k: v for k, v in b[sec].items() if k not in ("terminals", "bathymetry")}
            _diff(ka, kb, sec, sub_rows, warn)
        elif sec == "equipment_rules":  # max_per_berth ada di sheet Terminal KEK
            _diff({"loa_bands": a[sec]["loa_bands"]}, {"loa_bands": b[sec]["loa_bands"]}, sec, sub_rows, warn)
        elif sec == "tariffs":  # buku tarif ada di sheet Tarif & Tarif tunda
            continue
        elif sec == "ship_types":  # titik TCH ada di sheet TCH
            def strip(xs: list[dict]) -> list[dict]:
                return [{k: v for k, v in x.items() if k != "tch_points"} for x in xs]

            _diff(strip(a[sec]), strip(b[sec]), sec, sub_rows, warn)
        else:
            _diff(a[sec], b[sec], sec, sub_rows, warn)
        rows += [(p, v) for p, v in sub_rows if p not in kasus and not isinstance(v, dict | list)]
        warn += [f"{p}: nilai list/objek berbeda dari acuan — tidak terwakili template" for p, v in sub_rows
                 if p not in kasus and isinstance(v, dict | list)]
    return rows, warn


# ─── tulis ──────────────────────────────────────────────────────────────────────────────────────
def _daftar(base: Case) -> dict[str, list[str]]:
    return {"bentuk_muatan": [c.code for c in base.cargo_forms], "tipe_kapal": [t.code for t in base.ship_types],
            "kelas_tarif": [t.tariff_class for t in base.tariffs.classes], "bbm": [f.code for f in base.params.fuels],
            "harga_satuan": [u.key for u in base.unit_prices]}


def _validation(ws: Worksheet, col: int, c: Col, lists: dict[str, list[str]], max_row: int = 500) -> None:
    formula = None
    if c.choices:
        formula = f'"{",".join(c.choices)}"'
    elif c.ref and "!" in c.ref:
        sheet, letter = c.ref.split("!")
        formula = f"'{sheet}'!${letter}${FIRST_ROW}:${letter}${max_row}"
    elif c.ref in lists:
        j = list(lists).index(c.ref) + 1
        formula = f"'{DAFTAR}'!${get_column_letter(j)}$2:${get_column_letter(j)}${len(lists[c.ref]) + 1}"
    if formula and len(formula) < 255:
        dv = DataValidation(type="list", formula1=formula, allow_blank=True, errorStyle="warning",
                            error="Nilai di luar daftar", showErrorMessage=True)
        ws.add_data_validation(dv)
        letter = get_column_letter(col)
        dv.add(f"{letter}{FIRST_ROW}:{letter}{max_row}")


def _petunjuk(ws: Worksheet, base: Case, warnings: list[str], filled: bool) -> None:
    ws["A1"], ws["B1"] = "Versi template", TEMPLATE_VERSION
    ws["A1"].font = Font(bold=True)
    ws["A3"] = "Template input Vesper — satu file = satu kasus"
    ws["A3"].font = Font(bold=True, size=14)
    lines = [
        "Isi 4 sheet inti: Tenant & muatan (satu baris = satu aliran muatan), Pelabuhan, Kapal, Alat BM. Sheet "
        "Parameter sudah berisi nilai bawaan — ubah bila perlu. Sheet lain opsional (kosong = nilai acuan).",
        "Baris 1 = kunci kolom (jangan diubah), baris 2 = satuan & keterangan, data mulai baris 3. Sel kosong yang wajib "
        "atau punya nilai usulan akan DITANYAKAN saat import (tidak langsung ditolak).",
        "Tenant & komoditas dibentuk dari nama di sheet Tenant & muatan (id boleh kosong). Rujukan antar-sheet memakai "
        "id: port_id → Pelabuhan, kapal_rencana → Kapal, Alat BM.terminal_id → terminal KEK. Daftar pilihan muncul di sel.",
        "Rute dibuat otomatis: bolak-balik KEK ↔ pelabuhan (jarak_nm di sheet Pelabuhan); bermuatan ke KEK untuk "
        "inbound, dari KEK untuk outbound.",
        "Sheet Parameter: kolom nilai saja yang diisi (jalur = field kasus). Kosong = tidak ada (field opsional saja).",
        "Sheet TCH (opsional): titik tarif charter per tipe kapal untuk regresi TCH; tipe kapal yang muncul di sheet "
        "menggantikan titik acuan tipe itu, tipe lain (atau sheet kosong) memakai acuan.",
        "Sheet Tarif & Tarif tunda (opsional): buku tarif jasa kepelabuhanan — satu baris per kelas tarif (kode bebas, "
        "mis. satu kelas per pelabuhan) dan satu baris per kelas × rentang GT tunda. Bila Tarif berisi baris, seluruh "
        "kelas acuan diganti; kosong = acuan.",
        f"Bagian yang tidak ada di template diambil dari kasus acuan '{base.meta.name}': tipe kapal, BBM per pita "
        "daya, aturan alat, tarif pelabuhan (bila sheet Tarif kosong), parameter penyimpanan per bentuk muatan & alat lapangan, harga satuan "
        "investasi. Ubah lewat sheet 'Parameter lanjutan' (jalur | nilai), mis. tariffs.classes[utama].labuh_domestic_"
        "rp_per_gt atau unit_prices[dermaga_mp].price_rp. Kode yang boleh dipakai ada di sheet Daftar.",
        "Skenario dan rencana selain rencana utama tidak ada di template — simpan sebagai file kasus JSON.",
        "Import: layar 0 Vesper → Import file (.xlsx). Data kurang ditanyakan di dialog; galat format dilaporkan per "
        "sheet, baris, dan kolom.",
    ]
    for i, t in enumerate(lines, 5):
        ws.cell(i, 1, f"{i - 4}. {t}").alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[i].height = 44
    r = 5 + len(lines) + 1
    if filled and warnings:
        ws.cell(r, 1, "Peringatan export (bagian kasus yang tidak terwakili template):").font = Font(bold=True)
        for j, w in enumerate(warnings, r + 1):
            ws.cell(j, 1, w)
    ws.column_dimensions["A"].width = 120
    ws.column_dimensions["B"].width = 22


def write_template(base: Case, case: Case | None = None) -> tuple[bytes, list[str]]:
    """Template Excel: kosong (tabel kosong, sheet Kasus berisi nilai acuan) atau terisi dari `case`."""
    src = case or base
    forms = [c.code for c in src.cargo_forms]
    data = src.model_dump(mode="json")
    lists = _daftar(src)
    warnings: list[str] = []
    wb = Workbook()
    ws = wb.active
    ws.title = PETUNJUK

    # sheet tabel
    plan = src.plans[0] if src.plans else None
    port_of_flow, dist = _routes_out(src, warnings) if case else ({}, {})
    tenants = {t["id"]: t for t in data["tenants"]}
    coms = {c["id"]: c for c in data["commodities"]}
    if case is not None:
        used_t = {f["tenant_id"] for f in data["flows"]}
        warnings += [f"tenant {t}: tidak dipakai flow mana pun — tidak terwakili template" for t in tenants if t not in used_t]
    for t in TABLES:
        sh = wb.create_sheet(t.sheet)
        cols = table_columns(t, forms)
        for j, c in enumerate(cols, 1):
            h = sh.cell(1, j, c.key)
            h.font, h.fill = Font(bold=True), HEAD
            d = sh.cell(2, j, " · ".join(x for x in (c.unit, c.desc) if x)[:250] or None)
            d.font = GREY
            d.alignment = Alignment(wrap_text=True, vertical="top")
            if c.required:
                h.comment = Comment("wajib diisi", "Vesper")
            sh.column_dimensions[get_column_letter(j)].width = max(10, min(28, len(c.key) + 4))
            _validation(sh, j, c, lists)
        sh.row_dimensions[2].height = 48
        sh.freeze_panes = f"B{FIRST_ROW}"
        if case is None and t.sheet not in PREFILL:
            continue
        items = _at(data, t.path)
        if t.sheet == "Komoditas":  # hanya yang tidak terwakili sheet Tenant & muatan
            used_c = {f["commodity_id"] for f in data["flows"]}
            items = [c for c in items if c["id"] not in used_c or c.get("packaging") or c.get("note")]
        for i, item in enumerate(items):
            for j, c in enumerate(cols, 1):
                if c.key in FLOW_TENANT:
                    v = _get(tenants.get(item["tenant_id"], {}), c.key.split(".", 1)[1])
                elif c.key in FLOW_COMMODITY:
                    v = _get(coms.get(item["commodity_id"], {}), c.key.split(".", 1)[1])
                elif c.key == "port_id":
                    v = port_of_flow.get(item["id"])
                elif c.key == "kapal_rencana":
                    v = plan.ship_by_flow.get(item["id"]) if plan and item["id"] not in plan.ship_by_flow_phase else None
                elif c.key == "kapal_per_fase":
                    v = plan.ship_by_flow_phase.get(item["id"]) if plan else None
                elif c.key == "alat_rencana":
                    v = plan.equipment_by_terminal.get(item["id"]) if plan else None
                elif c.key == "max_per_berth":
                    v = src.equipment_rules.max_per_berth.get(item["id"])
                elif c.key == "jarak_nm":
                    v = dist.get(item["id"])
                else:
                    v = _get(item, c.key)
                sh.cell(FIRST_ROW + i, j, _cell_out(v, c))

    # sheet TCH (opsional) — sesudah Kapal
    st = wb.create_sheet(TCH, wb.sheetnames.index("Kapal") + 1)
    for j, c in enumerate(TCH_COLS, 1):
        h = st.cell(1, j, c.key)
        h.font, h.fill = Font(bold=True), HEAD
        st.cell(2, j, " · ".join(x for x in (c.unit, c.desc) if x) or None).font = GREY
        st.column_dimensions[get_column_letter(j)].width = 18
        _validation(st, j, c, lists)
    st.freeze_panes = f"B{FIRST_ROW}"
    if case is not None:
        r = FIRST_ROW
        for t in data["ship_types"]:
            for pt in t["tch_points"]:
                for j, c in enumerate(TCH_COLS, 1):
                    st.cell(r, j, t["code"] if c.key == "ship_type" else pt.get(c.key))
                r += 1

    # sheet Tarif & Tarif tunda (opsional) — sesudah Pelabuhan
    for k, (name, cols_) in enumerate(((TARIF, TARIF_COLS), (TUNDA, TUNDA_COLS))):
        sx = wb.create_sheet(name, wb.sheetnames.index("Pelabuhan") + 1 + k)
        for j, c in enumerate(cols_, 1):
            h = sx.cell(1, j, c.key)
            h.font, h.fill = Font(bold=True), HEAD
            sx.cell(2, j, " · ".join(x for x in (c.unit, c.desc) if x) or None).font = GREY
            sx.column_dimensions[get_column_letter(j)].width = max(12, min(26, len(c.key) + 2))
            _validation(sx, j, c, lists)
        sx.freeze_panes = f"B{FIRST_ROW}"
    if case is not None:
        tb = data["tariffs"]
        for i, row in enumerate(tb["classes"], FIRST_ROW):
            for j, c in enumerate(TARIF_COLS, 1):
                wb[TARIF].cell(i, j, _get(row, c.key))
        r = FIRST_ROW
        for row in tb["classes"]:
            for band, tug in zip(tb["tug_gt_bands"], row["tug"], strict=True):
                vals = {_T: row[_T], "gt_min": band["gt_min"], "gt_max": band.get("gt_max")} | tug
                for j, c in enumerate(TUNDA_COLS, 1):
                    wb[TUNDA].cell(r, j, vals.get(c.key))
                r += 1

    # sheet Kasus
    sk = wb.create_sheet(KASUS, 1)
    for j, h in enumerate(("jalur", "nilai", "satuan", "keterangan"), 1):
        c = sk.cell(1, j, h)
        c.font, c.fill = Font(bold=True), HEAD
    sk.cell(2, 1, "jalur field kasus (jangan diubah)").font = GREY
    sk.cell(2, 2, "isi / ubah nilai").font = GREY
    for i, r in enumerate(kasus_rows(src), FIRST_ROW):
        sk.cell(i, 1, r.path)
        v = sk.cell(i, 2, r.value)
        v.fill = INPUT
        sk.cell(i, 3, r.unit or None)
        sk.cell(i, 4, (r.desc or "") + (f" [{' / '.join(r.choices)}]" if r.choices else "") or None).font = GREY
    for col, w in zip("ABCD", (52, 26, 12, 90), strict=True):
        sk.column_dimensions[col].width = w
    sk.freeze_panes = f"B{FIRST_ROW}"

    # Parameter lanjutan
    sl = wb.create_sheet(LANJUTAN)
    for j, h in enumerate(("jalur", "nilai", "keterangan"), 1):
        c = sl.cell(1, j, h)
        c.font, c.fill = Font(bold=True), HEAD
    sl.cell(2, 1, "jalur override, mis. tariffs.classes[utama].labuh_domestic_rp_per_gt · "
                  "unit_prices[dermaga_mp].price_rp · storage.container_yard.dwell_days").font = GREY
    if case is not None:
        rows, w = lanjutan_rows(case, base)
        warnings += w
        for i, (p, v) in enumerate(rows, FIRST_ROW):
            sl.cell(i, 1, p)
            sl.cell(i, 2, v)
            sl.cell(i, 3, "berbeda dari acuan").font = GREY
    for col, w in zip("ABC", (64, 22, 40), strict=True):
        sl.column_dimensions[col].width = w

    # Daftar kode acuan
    sd = wb.create_sheet(DAFTAR)
    for j, (name, vals) in enumerate(lists.items(), 1):
        sd.cell(1, j, name).font = Font(bold=True)
        for i, v in enumerate(vals, 2):
            sd.cell(i, j, v)
        sd.column_dimensions[get_column_letter(j)].width = 22

    _petunjuk(ws, base, warnings, case is not None)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), warnings


def _routes_out(case: Case, warnings: list[str]) -> tuple[dict[str, str], dict[str, float]]:
    """Kasus → (flow → pelabuhan, pelabuhan → jarak NM) dari rute bolak-balik."""
    routes = case.by_id("routes")
    port_of: dict[str, str] = {}
    dist: dict[str, float] = {}
    for f in case.flows:
        r = routes.get(f.route_id)
        ends = [n for leg in (r.legs if r else []) for n in (leg.origin, leg.destination) if n != KEK]
        if not r or len(r.legs) != 2 or len(set(ends)) != 1:
            warnings.append(f"flow {f.id}: rute {f.route_id} bukan bolak-balik KEK ↔ satu pelabuhan — tidak terwakili")
            continue
        port_of[f.id] = ends[0]
        d = r.legs[0].distance_nm
        if ends[0] in dist and abs(dist[ends[0]] - d) > 1e-9:
            warnings.append(f"pelabuhan {ends[0]}: jarak berbeda antar rute ({dist[ends[0]]} vs {d})")
        dist[ends[0]] = d
    return port_of, dist


# ─── baca ───────────────────────────────────────────────────────────────────────────────────────
@dataclass
class _Rows:
    items: list[dict] = field(default_factory=list)
    extra: list[dict] = field(default_factory=list)
    excel_rows: list[int] = field(default_factory=list)
    cols: dict[str, int] = field(default_factory=dict)


def _read_table(ws: Any, cols: list[Col], issues: list[TemplateIssue]) -> _Rows:
    by_key = {c.key: c for c in cols}
    head = [c.value for c in ws[1]]
    out = _Rows(cols={str(h): j + 1 for j, h in enumerate(head) if h})
    for h in out.cols:
        if h not in by_key:
            issues.append(TemplateIssue(sheet=ws.title, row=1, column=get_column_letter(out.cols[h]),
                                        msg=f"kolom '{h}' tidak dikenal (kepala kolom jangan diubah)"))
    extra_keys = EXTRA_KEYS
    for r, row in enumerate(ws.iter_rows(min_row=FIRST_ROW, values_only=True), FIRST_ROW):
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in row):
            continue
        item: dict = {}
        extra: dict = {}
        for h, j in out.cols.items():
            c = by_key.get(h)
            if c is None or j - 1 >= len(row):
                continue
            v = _cell_in(row[j - 1], c)
            if v is None:
                continue
            if h in extra_keys:
                extra[h] = v
            else:
                _set(item, h, v)
        out.items.append(_prune(item))
        out.extra.append(extra)
        out.excel_rows.append(r)
    return out


def _prune(d: dict) -> dict:
    return {k: (_prune(v) if isinstance(v, dict) else v) for k, v in d.items() if not (isinstance(v, dict) and not v)}


def is_template(data: bytes) -> bool:
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True)
        return PETUNJUK in wb.sheetnames and wb[PETUNJUK]["B1"].value in (TEMPLATE_VERSION, *OLD_VERSIONS)
    except Exception:  # noqa: BLE001 — bukan xlsx
        return False


def _tenants_commodities(tables: dict, out: dict, issues: list[TemplateIssue]) -> None:
    """Tenant & komoditas dibentuk dari nama di sheet Tenant & muatan; sheet Komoditas (opsional) menimpa per id."""
    _, rows, _ = tables[FLOW]
    letter = {k: get_column_letter(j) for k, j in rows.cols.items()}
    tenants: dict[str, dict] = {}
    coms: dict[str, dict] = {}

    def merge(store: dict[str, dict], new: dict, r: int, what: str) -> None:
        old = store.get(new["id"])
        if old is None:
            store[new["id"]] = new
            return
        for k, v in new.items():
            if k in old and old[k] != v:
                issues.append(TemplateIssue(sheet=FLOW, row=r, column=letter.get(f"{what}.{k}") or letter.get(f"{what}_id"),
                                            msg=f"{what} '{new['id']}': {k} berbeda dengan baris sebelumnya "
                                                f"({old[k]!r} vs {v!r})"))
            old.setdefault(k, v)

    for it, ex, r in zip(rows.items, rows.extra, rows.excel_rows, strict=True):
        tname = ex.get("tenant.name") or it.get("tenant_id")
        if tname is not None:
            tid = str(it.get("tenant_id") or _slug(tname))
            it["tenant_id"] = tid
            t = {"id": tid, "name": str(tname)}
            if ex.get("tenant.sector"):
                t["sector"] = ex["tenant.sector"]
            merge(tenants, t, r, "tenant")
        cname = ex.get("commodity.name") or it.get("commodity_id")
        if cname is not None:
            cid = str(it.get("commodity_id") or _slug(cname))
            it["commodity_id"] = cid
            c = {"id": cid, "name": str(cname), "cargo_form": it.get("cargo_form")}
            for k in ("density_t_m3", "stowage_factor_m3_t"):
                if ex.get(f"commodity.{k}") is not None:
                    c[k] = ex[f"commodity.{k}"]
            merge(coms, c, r, "commodity")
    if "Komoditas" in tables:  # dicocokkan lewat id, atau lewat nama bila id di sheet Tenant & muatan dikosongkan
        by_name = {c["name"]: k for k, c in coms.items()}
        for it in tables["Komoditas"][1].items:
            key = it.get("id") if it.get("id") in coms else by_name.get(it.get("name")) or it.get("id")
            if key:
                coms[key] = {**coms.get(key, {}), **it, "id": key}
    out["tenants"] = list(tenants.values())
    out["commodities"] = list(coms.values())


def _used_terminals(tables: dict, out: dict) -> list[str]:
    trow = tables["Terminal KEK"][1].items if "Terminal KEK" in tables and tables["Terminal KEK"][1].items else None
    terms = trow if trow is not None else out["kek_site"]["terminals"]
    forms = {it.get("cargo_form") for it in tables[FLOW][1].items} if FLOW in tables else set()
    return [str(t.get("id")) for t in terms if set(t.get("cargo_forms") or []) & forms]


def _plan_equipment(tables: dict, out: dict, base: Case, rest: dict[str, Any]) -> dict[str, str]:
    """Alat rencana per terminal: sheet Terminal KEK, bila kosong rencana acuan yang alatnya ada di sheet Alat BM;
    jawaban `plan!alat!<terminal>` menimpa."""
    eq = {it["id"] for it in (tables["Alat BM"][1].items if "Alat BM" in tables else []) if it.get("id")}
    tk = tables.get("Terminal KEK")
    if tk is not None and tk[1].items:
        plan = {it["id"]: ex["alat_rencana"] for it, ex in zip(tk[1].items, tk[1].extra, strict=True)
                if ex.get("alat_rencana") and "id" in it}
    else:
        plan = {t: e for t, e in (base.plans[0].equipment_by_terminal if base.plans else {}).items() if e in eq}
    for k, v in rest.items():
        if k.startswith("plan!alat!") and v:
            plan[k.split("!", 2)[2]] = str(v)
    return plan


def _equipment_questions(tables: dict, out: dict, base: Case, rest: dict[str, Any]) -> list[TemplateQuestion]:
    plan = _plan_equipment(tables, out, base, rest)
    rows = tables["Alat BM"][1].items if "Alat BM" in tables else []
    qs = []
    for t in _used_terminals(tables, out):
        if t in plan:
            continue
        ch = [str(it["id"]) for it in rows if it.get("id") and it.get("terminal_id") == t]
        qs.append(TemplateQuestion(
            id=f"plan!alat!{t}", sheet="Terminal KEK", key="alat_rencana", label=f"Alat B/M rencana terminal {t}",
            level="disarankan", kind="choice", choices=ch or None, suggested=ch[0] if ch else None,
            reason="alat yang dipakai hitung manual; optimasi tetap bisa memilih alat lain"))
    return qs


class TemplateQuestion(BaseModel):
    """Satu data yang perlu dilengkapi pengguna saat import (Tahap 14b)."""

    id: str = Field(description="`Sheet!kolom!baris` untuk sel, atau `plan!alat!<terminal>`")
    sheet: str
    row: int | None = None
    column: str | None = Field(None, description="huruf kolom Excel")
    key: str = Field(description="kunci kolom / field")
    label: str = Field(description="kalimat pertanyaan siap tampil")
    level: Literal["wajib", "disarankan"]
    kind: Literal["num", "int", "str", "bool", "list", "choice"] = "str"
    unit: str = ""
    choices: list[str] | None = None
    suggested: Any = Field(None, description="nilai usulan (boleh diubah); None = tanpa usulan")
    reason: str = ""


class NeedsInput(Exception):  # noqa: N818 — bukan galat: import butuh jawaban pengguna
    """`read_template(..., ask=True)`: ada data yang perlu ditanyakan; kirim ulang dengan `answers`."""

    def __init__(self, questions: list[TemplateQuestion], warnings: list[str]):
        super().__init__(f"{len(questions)} data perlu dilengkapi")
        self.questions = questions
        self.warnings = warnings


VOL_IND = ("volume.start_year", "volume.initial", "volume.maximum", "volume.growth_rate")
VOL_RAT = ("volume.basis_flow_id", "volume.ratio")
#: bentuk muatan yang payload / penyimpanannya butuh massa jenis
DENSITY_FORMS = ("CC", "CK", "GC")


def _slug(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).strip().lower()).strip("_") or "x"


def _apply_answers(wb: Any, answers: dict[str, Any]) -> dict[str, Any]:
    """Jawaban sel (`Sheet!kolom!baris`) diisikan ke workbook seperti diketik pengguna; sisanya dikembalikan."""
    rest: dict[str, Any] = {}
    for qid, val in answers.items():
        parts = qid.split("!")
        if len(parts) != 3 or parts[0] not in wb.sheetnames or not parts[2].isdigit():
            rest[qid] = val
            continue
        ws = wb[parts[0]]
        head = {str(c.value): c.column for c in ws[1] if c.value}
        col = head.get(parts[1])
        if col is None:  # kolom opsional dihapus pengguna → tambahkan lagi
            col = ws.max_column + 1
            ws.cell(1, col, parts[1])
        ws.cell(int(parts[2]), col, ";".join(map(str, val)) if isinstance(val, list) else (None if val == "" else val))
    return rest


def _choices(c: Col, wb: Any, out: dict, tables: dict, lists: dict[str, list[str]]) -> list[str] | None:
    if c.choices:
        return list(c.choices)
    ref = c.ref or ""
    if "!" in ref:
        sheet = ref.split("!")[0].strip("'")
        if sheet == "Terminal KEK" and not (sheet in tables and tables[sheet][1].items):
            return [t["id"] for t in out["kek_site"]["terminals"]]
        if sheet in tables:
            return [str(it["id"]) for it in tables[sheet][1].items if it.get("id")]
        return None
    if ref == "kelas_tarif" and TARIF in wb.sheetnames:
        own = [str(r[0]) for r in wb[TARIF].iter_rows(min_row=FIRST_ROW, max_col=1, values_only=True) if r[0]]
        return own or lists.get(ref)
    return lists.get(ref)


def _questions(wb: Any, tables: dict, out: dict, base: Case, answered: set[str]) -> list[TemplateQuestion]:
    """Sel kosong di sheet tabel: kolom wajib (tanpa nilai bawaan) dan kolom yang punya nilai usulan."""
    lists = _daftar(base)
    compat = {k: set(v) for k, v in base.compatibility.items()}
    ship_type = {it.get("id"): it.get("ship_type") for it in (tables["Kapal"][1].items if "Kapal" in tables else [])}
    acuan_density = {c.id: c.density_t_m3 for c in base.commodities if c.density_t_m3}
    form_density: dict[str, list[float]] = {}
    for c in base.commodities:
        if c.density_t_m3:
            form_density.setdefault(c.cargo_form, []).append(c.density_t_m3)
    com_sheet = {it.get("id"): it for it in (tables["Komoditas"][1].items if "Komoditas" in tables else [])}
    qs: list[TemplateQuestion] = []

    def add(q: TemplateQuestion) -> None:
        if q.id not in answered and all(x.id != q.id for x in qs):
            qs.append(q)

    for sheet, (_t, rows, cols) in tables.items():
        letter = {k: get_column_letter(j) for k, j in rows.cols.items()}
        by_key = {c.key: c for c in cols}
        for it, ex, r in zip(rows.items, rows.extra, rows.excel_rows, strict=True):
            def val(k: str) -> Any:
                return ex.get(k) if k in EXTRA_KEYS else _get(it, k)  # noqa: B023

            what = f"{sheet} baris {r}" + (f" ({it['id']})" if it.get("id") else "")
            need = [c for c in cols if c.required]
            if sheet == FLOW:
                ratio = val("volume.mode") == "ratio" or (val("volume.mode") is None and (
                    val("volume.basis_flow_id") is not None or val("volume.ratio") is not None))
                need += [by_key[k] for k in (VOL_RAT if ratio else VOL_IND) if k in by_key]
                if val("tenant_id") is not None:  # id saja cukup: nama = id
                    need = [c for c in need if c.key != "tenant.name"]
                if val("commodity_id") is not None:
                    need = [c for c in need if c.key != "commodity.name"]
            for c in need:
                if val(c.key) is not None:
                    continue
                ch = _choices(c, wb, out, tables, lists)
                sug = None
                if sheet == FLOW and c.key == "id" and val("tenant.name") and val("direction"):
                    sug = f"{'in' if val('direction') == 'inbound' else 'out'}.{_slug(val('tenant.name'))}"
                add(TemplateQuestion(
                    id=f"{sheet}!{c.key}!{r}", sheet=sheet, row=r, column=letter.get(c.key), key=c.key,
                    label=f"{what}: {c.key}" + (f" — {c.desc}" if c.desc else ""), level="wajib",
                    kind="choice" if ch else c.kind, unit=c.unit, choices=ch, suggested=sug,
                    reason="kolom wajib, tidak punya nilai bawaan"))
            if sheet == FLOW:
                cid = val("commodity_id") or (_slug(val("commodity.name")) if val("commodity.name") else None)
                cs = com_sheet.get(cid, {})
                if (val("unit") == "ton" and val("cargo_form") in DENSITY_FORMS and val("commodity.density_t_m3") is None
                        and val("commodity.stowage_factor_m3_t") is None and not cs.get("density_t_m3")
                        and not cs.get("stowage_factor_m3_t")):
                    pool = sorted(form_density.get(val("cargo_form"), []))
                    sug = acuan_density.get(cid) or (pool[len(pool) // 2] if pool else None)
                    add(TemplateQuestion(
                        id=f"{sheet}!commodity.density_t_m3!{r}", sheet=sheet, row=r,
                        column=letter.get("commodity.density_t_m3"), key="commodity.density_t_m3",
                        label=f"{what}: massa jenis {val('commodity.name') or cid}", level="disarankan", kind="num",
                        unit="t/m³", suggested=sug,
                        reason="dipakai payload terbatas volume & luas/volume penyimpanan; usulan dari kasus acuan"))
                if val("kapal_rencana") is None and val("kapal_per_fase") is None:
                    ok = compat.get(str(val("cargo_form")), set())
                    add(TemplateQuestion(
                        id=f"{sheet}!kapal_rencana!{r}", sheet=sheet, row=r, column=letter.get("kapal_rencana"),
                        key="kapal_rencana", label=f"{what}: kapal rencana", level="disarankan", kind="choice",
                        choices=[sid for sid, st in ship_type.items() if sid and st in ok] or None,
                        reason="kosong = hitung manual flow ini belum lengkap; kapal dipilih lewat optimasi"))
            if sheet == "Pelabuhan" and val("longest_berth_m") is None:
                add(TemplateQuestion(
                    id=f"{sheet}!longest_berth_m!{r}", sheet=sheet, row=r, column=letter.get("longest_berth_m"),
                    key="longest_berth_m", label=f"{what}: panjang dermaga terpanjang", level="disarankan", kind="num",
                    unit="m", reason="kosong = kelayakan LOA kapal di pelabuhan ini tidak dicek"))
    return qs


def read_template(data: bytes, base: Case, answers: dict[str, Any] | None = None,
                  ask: bool = False) -> tuple[Case, list[str]]:
    """Template terisi → Case (divalidasi). Galat format → `TemplateError` (sheet/baris/kolom).

    Data kurang (Tahap 14b): `ask=True` → `NeedsInput` berisi pertanyaan (wajib & disarankan) bila ada yang belum
    dijawab; `answers` (id pertanyaan → nilai) diisikan ke sel sebelum dibaca. `ask=False` (skrip): yang wajib jadi
    galat, yang disarankan memakai nilai usulan (dicatat di peringatan).

    Tahap 16a: adapter xlsx — nilai sel disalin ke `Book` lalu dibaca inti `read_book` (sama dengan wizard)."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:  # noqa: BLE001
        raise TemplateError([TemplateIssue(sheet="-", msg=f"bukan file Excel (.xlsx) yang bisa dibaca: {e}")]) from e
    return read_book(Book.from_openpyxl(wb), base, answers, ask)


def read_book(wb: Book, base: Case, answers: dict[str, Any] | None = None,
              ask: bool = False) -> tuple[Case, list[str]]:
    """Inti pembentuk kasus (Tahap 16a, SPEC §4.13): buku sel (sheet tabel inti + Parameter, opsional lain) → Case.
    Dipakai import Excel (`read_template`) dan wizard (`wizard.build`); tanpa objek openpyxl."""
    version = wb[PETUNJUK]["B1"].value if PETUNJUK in wb.sheetnames else None
    if version in OLD_VERSIONS:
        raise TemplateError([TemplateIssue(sheet=PETUNJUK, row=1, column="B", msg=(
            f"template versi lama ({version}) tidak dipakai lagi; unduh template {TEMPLATE_VERSION} dari layar 0 dan "
            "pindahkan isinya (Tenant & Muatan & Komoditas → sheet 'Tenant & muatan', Kasus → 'Parameter')."))])
    if version != TEMPLATE_VERSION:
        raise TemplateError([TemplateIssue(sheet=PETUNJUK, row=1, column="B", msg=(
            f"bukan template Vesper ({TEMPLATE_VERSION}); unduh template dari layar 0. Workbook kelompok (format "
            "bebas) dipindahkan ke template lebih dulu."))])
    answers = dict(answers or {})
    rest = _apply_answers(wb, answers)
    warnings: list[str] = []
    forms = [c.code for c in base.cargo_forms]

    def read_tables(issues: list[TemplateIssue]) -> dict[str, tuple[Table, _Rows, list[Col]]]:
        tabs: dict[str, tuple[Table, _Rows, list[Col]]] = {}
        for t in TABLES:
            if t.sheet in wb.sheetnames:
                cols = table_columns(t, forms)
                tabs[t.sheet] = (t, _read_table(wb[t.sheet], cols, issues), cols)
            elif t.sheet in CORE:
                issues.append(TemplateIssue(sheet=t.sheet, msg="sheet inti tidak ada"))
        return tabs

    issues: list[TemplateIssue] = []
    out = base.model_dump(mode="json")
    out["meta"]["source_files"] = []  # Tahap 16a: berkas sumber acuan tidak ikut ke kasus dari template / wizard
    tables = read_tables(issues)
    qs = _questions(wb, tables, out, base, set(answers))
    plan_eq_q: list[TemplateQuestion] = []
    if not issues:
        plan_eq_q = _equipment_questions(tables, out, base, rest)
        qs += [q for q in plan_eq_q if q.id not in answers]
    if ask and qs and not issues:
        raise NeedsInput(qs, warnings)
    if not ask and qs:
        auto = {q.id: q.suggested for q in qs if q.level == "disarankan" and q.suggested is not None}
        for q in qs:
            if q.level == "wajib":
                issues.append(TemplateIssue(sheet=q.sheet, row=q.row, column=q.column, msg=f"{q.key}: wajib diisi"))
            elif q.suggested is not None:  # yang tanpa usulan dibiarkan kosong tanpa peringatan (tidak ada yang diubah)
                warnings.append(f"{q.label}: kosong → usulan {q.suggested}")
        if auto and not issues:
            rest |= _apply_answers(wb, auto)
            tables = read_tables(issues)
    if issues:
        raise TemplateError(issues)

    out["scenarios"] = []
    out["plans"] = out["plans"][:1]
    for sheet, (t, rows, _) in tables.items():
        if sheet == "Komoditas" or (sheet in ACUAN_IF_EMPTY and not rows.items):
            continue  # Komoditas digabung di bawah; opsional kosong = acuan
        parent = _at(out, t.path[:-1]) if len(t.path) > 1 else out
        parent[t.path[-1]] = rows.items
    if "Asumsi" not in tables:
        out["assumptions"] = []
    for sheet in NONEMPTY:
        if sheet in tables and not tables[sheet][1].items:
            issues.append(TemplateIssue(sheet=sheet, row=FIRST_ROW, msg="sheet kosong — minimal satu baris"))

    # tenant & komoditas dari sheet Tenant & muatan (+ sheet Komoditas opsional menimpa / menambah)
    if FLOW in tables:
        _tenants_commodities(tables, out, issues)
        for it in tables[FLOW][1].items:  # Tahap 16a: mode volume kosong → disimpulkan dari kolom yang terisi
            vol = it.get("volume")
            if isinstance(vol, dict) and "mode" not in vol:
                vol["mode"] = "ratio" if ("basis_flow_id" in vol or "ratio" in vol) else "independent"

    # rute bolak-balik & rencana
    if FLOW in tables and "Pelabuhan" in tables:
        _, prow, pcols = tables["Pelabuhan"]
        dist = {it.get("id"): ex.get("jarak_nm") for it, ex in zip(prow.items, prow.extra, strict=True)}
        prow_of = {it.get("id"): r for it, r in zip(prow.items, prow.excel_rows, strict=True)}
        _, frow, fcols = tables[FLOW]
        used: dict[str, set[str]] = {}
        for it, ex in zip(frow.items, frow.extra, strict=True):
            if ex.get("port_id"):
                used.setdefault(ex["port_id"], set()).add(it.get("direction", ""))
        routes: dict[str, dict] = {}
        letter = {k: get_column_letter(j) for k, j in frow.cols.items()}
        for it, ex, r in zip(frow.items, frow.extra, frow.excel_rows, strict=True):
            port = ex.get("port_id")
            if not port:
                issues.append(TemplateIssue(sheet=FLOW, row=r, column=letter.get("port_id"), msg="port_id wajib diisi"))
                continue
            if port not in dist:
                issues.append(TemplateIssue(sheet=FLOW, row=r, column=letter.get("port_id"),
                                            msg=f"pelabuhan '{port}' tidak ada di sheet Pelabuhan"))
                continue
            d = dist[port]
            if not isinstance(d, int | float) or d <= 0:
                issues.append(TemplateIssue(sheet="Pelabuhan", row=prow_of.get(port), column=get_column_letter(
                    pcols.index(next(c for c in pcols if c.key == "jarak_nm")) + 1), msg="jarak_nm wajib > 0"))
                continue
            inbound = it.get("direction") == "inbound"
            rid = f"rt.{port}" if len(used[port]) == 1 else f"rt.{port}.{'in' if inbound else 'out'}"
            name = next((p.get("name") for p in prow.items if p.get("id") == port), port)
            routes[rid] = {"id": rid, "name": f"{name} – {KEK}", "pattern": "round_trip", "legs": [
                {"origin": port if inbound else KEK, "destination": KEK if inbound else port, "distance_nm": d,
                 "laden": True},
                {"origin": KEK if inbound else port, "destination": port if inbound else KEK, "distance_nm": d,
                 "laden": False}]}
            it["route_id"] = rid
        out["routes"] = list(routes.values())
        if out["plans"]:
            p = out["plans"][0]
            p["ship_by_flow"] = {it["id"]: ex["kapal_rencana"] for it, ex in zip(frow.items, frow.extra, strict=True)
                                 if ex.get("kapal_rencana") and "id" in it and not ex.get("kapal_per_fase")}
            p["ship_by_flow_phase"] = {it["id"]: ex["kapal_per_fase"] for it, ex in
                                       zip(frow.items, frow.extra, strict=True) if ex.get("kapal_per_fase") and "id" in it}
    trow = tables["Terminal KEK"][1] if "Terminal KEK" in tables and tables["Terminal KEK"][1].items else None
    if trow is not None:
        out["equipment_rules"]["max_per_berth"] = {it["id"]: ex["max_per_berth"] for it, ex in
                                                   zip(trow.items, trow.extra, strict=True)
                                                   if ex.get("max_per_berth") is not None and "id" in it}
    if out["plans"]:
        out["plans"][0]["equipment_by_terminal"] = _plan_equipment(tables, out, base, rest)

    # TCH (opsional): tipe yang muncul menggantikan titik acuan
    if TCH in wb.sheetnames:
        trows = _read_table(wb[TCH], TCH_COLS, issues)
        types_ = {t["code"]: t for t in out["ship_types"]}
        points: dict[str, list[dict]] = {}
        for it, r in zip(trows.items, trows.excel_rows, strict=True):
            code = it.pop("ship_type", None)
            if code not in types_:
                issues.append(TemplateIssue(sheet=TCH, row=r, column="A", msg=(
                    f"tipe kapal '{code}' tidak dikenal (sheet Daftar: {', '.join(types_)})")))
                continue
            points.setdefault(code, []).append(it)
        for code, pts in points.items():
            types_[code]["tch_points"] = pts

    # Tarif & Tarif tunda (opsional): seluruh buku tarif diganti bila sheet Tarif berisi baris
    if TARIF in wb.sheetnames:
        crow = _read_table(wb[TARIF], TARIF_COLS, issues)
        if crow.items:
            _read_tariffs(wb, crow, out, issues)

    # Kasus & Parameter lanjutan (jalur | nilai)
    nullable = {r.path: r for r in kasus_rows(base)}
    for sheet in (KASUS, LANJUTAN):
        if sheet not in wb.sheetnames:  # Parameter & Parameter lanjutan opsional (Tahap 14b): nilai acuan
            continue
        for r, row in enumerate(wb[sheet].iter_rows(min_row=FIRST_ROW, max_col=2, values_only=True), FIRST_ROW):
            path, val = (row + (None, None))[:2]
            if not path or not str(path).strip():
                continue
            path = str(path).strip()
            if isinstance(val, str) and not val.strip():
                val = None
            kv = nullable.get(path)
            if val is None and sheet == LANJUTAN:
                continue
            if val is None and kv is not None and not kv.nullable:
                issues.append(TemplateIssue(sheet=sheet, row=r, column="B", msg=f"{path}: wajib diisi"))
                continue
            if kv is not None and isinstance(val, int | float) and not isinstance(val, bool) and kv.choices is None \
                    and isinstance(kv.value, str):
                val = str(int(val)) if float(val).is_integer() else str(val)
            try:
                apply_overrides(out, [Override(path=path, mode="set", value=val)])
            except OverrideError as e:
                issues.append(TemplateIssue(sheet=sheet, row=r, column="A", msg=str(e)))
            except ValidationError as e:  # nilai berbentuk tak didukung (mis. daftar) → galat sel, bukan 500
                issues.append(TemplateIssue(sheet=sheet, row=r, column="B", msg=f"{path}: nilai tidak valid "
                                            f"({e.errors(include_url=False)[0]['msg']})"))
    if issues:
        raise TemplateError(issues)
    try:
        case = Case.model_validate(out)
    except ValidationError as e:
        raise TemplateError(_map_errors(e, tables)) from e
    return case, warnings


def _band_label(lo: float, hi: float | None) -> str:
    return f"{lo:g}–{'' if hi is None else format(hi, 'g')}"


def _read_tariffs(wb: Any, crow: _Rows, out: dict, issues: list[TemplateIssue]) -> None:
    """Sheet Tarif (+ Tarif tunda) → `out["tariffs"]`; rentang GT = rentang yang muncul di Tarif tunda."""
    classes: list[dict] = []
    seen: set[str] = set()
    for it, r in zip(crow.items, crow.excel_rows, strict=True):
        code = it.get(_T)
        if code in seen:
            issues.append(TemplateIssue(sheet=TARIF, row=r, column="A", msg=f"kelas tarif '{code}' ganda"))
        seen.add(code)
        classes.append(it | {"tug": []})
    trows = _read_table(wb[TUNDA], TUNDA_COLS, issues) if TUNDA in wb.sheetnames else _Rows()
    bands = sorted({(it.get("gt_min"), it.get("gt_max")) for it in trows.items
                    if isinstance(it.get("gt_min"), int | float)}, key=lambda b: b[0])
    idx = {b: i for i, b in enumerate(bands)}
    tug: dict[str, list[dict | None]] = {c.get(_T): [None] * len(bands) for c in classes}
    for it, r in zip(trows.items, trows.excel_rows, strict=True):
        code, b = it.pop(_T, None), (it.pop("gt_min", None), it.pop("gt_max", None))
        if code not in tug:
            issues.append(TemplateIssue(sheet=TUNDA, row=r, column="A",
                                        msg=f"kelas tarif '{code}' tidak ada di sheet Tarif"))
        elif b in idx:
            tug[code][idx[b]] = it
    for c in classes:
        miss = [_band_label(lo, hi) for (lo, hi), t in zip(bands, tug[c.get(_T)], strict=True) if t is None]
        if not bands or miss:
            issues.append(TemplateIssue(sheet=TUNDA, msg=f"kelas '{c.get(_T)}': tarif tunda rentang GT "
                                        f"{', '.join(miss) or '(belum ada)'} belum diisi"))
        c["tug"] = [t for t in tug[c.get(_T)] if t is not None]
    out["tariffs"] = {"classes": classes, "tug_gt_bands": [{"gt_min": lo, "gt_max": hi} for lo, hi in bands]}


def _map_errors(e: ValidationError, tables: dict[str, tuple[Table, _Rows, list[Col]]]) -> list[TemplateIssue]:
    issues: list[TemplateIssue] = []
    for er in e.errors(include_url=False, include_input=False):
        loc = list(er["loc"])
        hit = None
        for t, rows, cols in tables.values():
            n = len(t.path)
            if [str(x) for x in loc[:n]] == list(t.path) and len(loc) > n and isinstance(loc[n], int):
                rest = [str(x) for x in loc[n + 1:]]
                keys = {c.key: j for j, c in enumerate(cols, 1)}
                key = next((".".join(rest[:k]) for k in range(len(rest), 0, -1) if ".".join(rest[:k]) in keys), None)
                if key is None:  # union bertanda (mis. volume.independent.growth_rate)
                    flat = [x for x in rest if x not in ("independent", "ratio")]
                    key = ".".join(flat) if ".".join(flat) in keys else None
                i = loc[n]
                hit = TemplateIssue(sheet=t.sheet, row=rows.excel_rows[i] if i < len(rows.excel_rows) else None,
                                    column=get_column_letter(keys[key]) if key else None,
                                    msg=f"{key or '.'.join(rest) or 'baris'}: {er['msg']}")
                break
        if hit:
            issues.append(hit)
        elif loc and loc[0] == "tariffs":
            row = FIRST_ROW + loc[2] if len(loc) > 2 and loc[1] == "classes" and isinstance(loc[2], int) else None
            issues.append(TemplateIssue(sheet=TARIF, row=row, msg=f"{'.'.join(map(str, loc[3:])) or 'kelas'}: {er['msg']}"))
        elif len(loc) > 2 and loc[0] == "ship_types" and loc[2] == "tch_points":
            issues.append(TemplateIssue(sheet=TCH, msg=f"{'.'.join(map(str, loc[3:])) or 'titik'}: {er['msg']}"))
        elif not loc and "Case tidak valid" in er["msg"]:  # integritas lintas sheet: satu baris per masalah
            for line in er["msg"].split("\n- ")[1:]:
                issues.append(TemplateIssue(sheet=_sheet_of(line), msg=line.strip()))
        else:
            issues.append(TemplateIssue(sheet=KASUS, msg=f"{'.'.join(map(str, loc)) or 'kasus'}: {er['msg']}"))
    return issues


#: awalan pesan integritas Case → sheet template yang kemungkinan perlu dibetulkan
_PREFIX = (("horizon", "Fase"), ("flow", FLOW), ("plan", FLOW), ("equipment_rules", "Terminal KEK"),
           ("equipment", "Alat BM"), ("terminal", "Terminal KEK"), ("kek_site", "Terminal KEK"), ("ship", "Kapal"),
           ("port", "Pelabuhan"), ("route", FLOW), ("commodit", FLOW), ("tenant", FLOW),
           ("bentuk muatan", "Terminal KEK"))


def _sheet_of(msg: str) -> str:
    low = msg.strip().lower()
    return next((sheet for pre, sheet in _PREFIX if low.startswith(pre)), KASUS)


def v2_tables(tables: dict[str, list[tuple[dict, dict]]]) -> dict[str, list[tuple[dict, dict]]]:
    """Untuk skrip ekstraksi (K21/K24): tabel berbentuk Tenant / Komoditas / Muatan (kunci kolom model) → sheet
    `Tenant & muatan` (nama tenant & komoditas per baris flow); Komoditas tetap ditulis utuh di sheet opsionalnya."""
    tenants = {v["id"]: v for v, _ in tables.get("Tenant", [])}
    coms = {v["id"]: v for v, _ in tables.get("Komoditas", [])}
    rows = []
    for v, refs in tables.get("Muatan", []):
        r = dict(v)
        ten, com = tenants.get(v.get("tenant_id"), {}), coms.get(v.get("commodity_id"), {})
        for k in ("name", "sector"):
            if ten.get(k) is not None:
                r[f"tenant.{k}"] = ten[k]
        for k in ("name", "density_t_m3", "stowage_factor_m3_t"):
            if com.get(k) is not None:
                r[f"commodity.{k}"] = com[k]
        rows.append((r, refs))
    out = {k: v for k, v in tables.items() if k not in ("Tenant", "Muatan")}
    out[FLOW] = rows
    return out
