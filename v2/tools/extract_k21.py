"""Ekstraksi workbook TPT Kelompok 21 (KEK Gresik) lewat template standar Vesper (Tahap 12b, SPEC §4.11, §11.2).

Skrip sekali pakai (keputusan pengguna 2026-11-29): sel workbook K21 → template standar (template kosong acuan K15 +
isi) → `read_template` (acuan K15 untuk bagian di luar template) → refs sel sumber ditempel per field → kasus.

Menghasilkan:
  1. cases/k21-gresik.json               — input kasus (lolos validasi `Case`, refs = sel K21 asal)
  2. engine/tests/golden/k21_excel.json  — angka kunci Excel K21 per mata rantai sebagai PEMBANDING (bukan tiruan
     rumus penuh; tiap seri ditandai `affected_by` = temuan audit A35+ yang membuatnya berbeda dari engine)
  3. (opsi --template PATH) template terisi yang dibaca, untuk diperiksa di Excel

Jalankan dari folder v2:
  uv run --project engine python tools/extract_k21.py "../referensi/K21/KELOMPOK 21_…_Perhitungan.xlsx"
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

from tpt_engine.domain import Case, load_case
from tpt_engine.scenario.overrides import resolve
from tpt_engine.template.workbook import (
    FIRST_ROW,
    KASUS,
    LANJUTAN,
    TCH,
    read_template,
    v2_tables,
    write_template,
)

V2 = Path(__file__).resolve().parents[1]
OUT_CASE = V2 / "cases" / "k21-gresik.json"
OUT_GOLDEN = V2 / "engine" / "tests" / "golden" / "k21_excel.json"
ACUAN = V2 / "cases" / "k15-batam.json"
HP_PER_KW = 1.341  # Model!AA18

SHEETS = ("Data Awal", "Muatan new", "Pelabuhan Inbound New", "Pelabuhan Outbound New", "Proyeksi", "Rute",
          "Data Kapal", "TCH", "Model", "Tarif Pelabuhan Baru", "Fasilitas Perairan", "Note", "Catatan")


class Book:
    def __init__(self, path: Path):
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        self.cells: dict[str, dict[str, Any]] = {}
        for name in SHEETS:
            d: dict[str, Any] = {}
            for row in wb[name].iter_rows():
                for c in row:
                    if c.value is not None and getattr(c, "coordinate", None):
                        d[c.coordinate] = c.value
            self.cells[name] = d
        wb.close()

    def v(self, sheet: str, coord: str) -> Any:
        return self.cells[sheet].get(coord)

    def num(self, sheet: str, coord: str) -> float:
        x = self.v(sheet, coord)
        if not isinstance(x, int | float):
            raise ValueError(f"{sheet}!{coord} bukan angka: {x!r}")
        return float(x)

    def row(self, sheet: str, row: int, c0: str, n: int) -> list[float]:
        j = column_index_from_string(c0)
        return [float(self.v(sheet, f"{get_column_letter(j + k)}{row}") or 0.0) for k in range(n)]


def ref(sheet: str, coord: str) -> str:
    return f"{sheet}!{coord}"


# ───────────────────────────────────────────────────────────────────────────────────────────────
# isi template: baris = {kolom: nilai}, refs = {kolom: sel}
# ───────────────────────────────────────────────────────────────────────────────────────────────
TENANTS = [  # (id, baris Data Awal, sektor)
    ("jasa", 5, "energi"), ("fantasi", 6, "elektronik"), ("bumi", 7, "pertambangan"), ("baru", 8, "makanan"),
    ("hasta", 9, "pertanian"),
]
TENANT_NAMES = {"jasa": "PT Jasa Indo", "fantasi": "PT Fantasi Berkah", "bumi": "PT Bumi Energi",
                "baru": "PT Baru Sentosa", "hasta": "PT Hasta Karya"}

#: pelabuhan: id → (sheet, kolom, baris jarak Rute, kelas tarif baris Tarif Pelabuhan Baru, negara, jenis)
PORTS = {
    "yanbu": ("Pelabuhan Inbound New", "C", "X4", 7, "Arab Saudi", "foreign"),
    "malili": ("Pelabuhan Inbound New", "D", "X5", 8, "Indonesia", "domestic"),
    "kendari": ("Pelabuhan Inbound New", "E", "X6", 9, "Indonesia", "domestic"),
    "mundra": ("Pelabuhan Inbound New", "F", "X7", 10, "India", "foreign"),
    "loktuan": ("Pelabuhan Inbound New", "G", "X8", 11, "Indonesia", "domestic"),
    "bitung": ("Pelabuhan Outbound New", "C", "X12", 12, "Indonesia", "domestic"),
    "tokyo": ("Pelabuhan Outbound New", "D", "X13", 13, "Jepang", "foreign"),
    "shanghai": ("Pelabuhan Outbound New", "E", "X14", 14, "China", "foreign"),
    "singapura": ("Pelabuhan Outbound New", "F", "X15", 15, "Singapura", "foreign"),
    "ambon": ("Pelabuhan Outbound New", "G", "X16", 16, "Indonesia", "domestic"),
}
CLASS = {"Utama": "utama", "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5"}

#: flow: (id, tenant, arah, komoditas, bentuk, satuan, pelabuhan, kode kapal rencana, baris Model, sumber volume)
FLOWS = [
    ("in.jasa", "jasa", "inbound", "hsd", "CC", "ton", "yanbu", "CC3", 7, 5),
    ("in.fantasi", "fantasi", "inbound", "aluminium", "PK", "TEU", "malili", "PK1", 8, 6),
    ("in.bumi", "bumi", "inbound", "bijih_nikel", "CK", "ton", "kendari", "CK5", 9, 7),
    ("in.baru", "baru", "inbound", "gandum", "CK", "ton", "mundra", "CK5", 10, 8),
    ("in.hasta", "hasta", "inbound", "pupuk_karung", "GC", "ton", "loktuan", "GC4", 11, 9),
    ("out.jasa", "jasa", "outbound", "hsd", "CC", "ton", "bitung", "CC5", 12, ("in.jasa", 0.55, "Proyeksi!C34 = 55%*C6")),
    ("out.fantasi", "fantasi", "outbound", "baja_ringan", "PK", "TEU", "tokyo", "PK1", 13,
     ("in.fantasi", 2.0, "Proyeksi!C35 = C7*2 (Data Awal!F15)")),
    ("out.bumi", "bumi", "outbound", "nickel_pig_iron", "GC", "ton", "shanghai", "GC1", 14,
     ("in.bumi", 0.3, "Proyeksi!C36 = 0.3*C8 (Data Awal!F16)")),
    ("out.baru", "baru", "outbound", "makanan_ringan", "PK", "ton", "singapura", "PK1", 15,
     ("in.baru", 0.5, "Proyeksi!I37 = 0.5*I9/'Muatan new'!J66 (TEU; v2: ton, konversi TEU oleh engine, A46)")),
    ("out.hasta", "hasta", "outbound", "pupuk_karung", "GC", "ton", "ambon", "GC4", 16,
     ("in.hasta", 0.45, "Proyeksi!C38 = 45%*C10 (Data Awal!F18)")),
]

#: kode opsi kapal (Model!D3:W3) → baris Data Kapal
SHIP_ROWS = {"GC1": 4, "GC2": 5, "GC3": 6, "GC4": 7, "GC5": 8, "PK1": 9, "PK2": 10, "PK3": 11, "PK4": 12, "PK5": 13,
             "CK1": 14, "CK2": 15, "CK3": 16, "CK4": 17, "CK5": 18, "CC1": 19, "CC2": 20, "CC3": 21, "CC4": 22,
             "CC5": 23}
SHIP_TYPE = {"GC": "general_cargo_ship", "PK": "container_ship", "CK": "bulk_carrier", "CC": "tanker"}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.strip().lower()).strip("_")


def build(b: Book) -> tuple:
    tables: dict[str, list[tuple[dict, dict]]] = {}

    def add(sheet: str, values: dict, refs: dict | None = None) -> None:
        tables.setdefault(sheet, []).append((values, refs or {}))

    # Tenant
    for tid, r, sector in TENANTS:
        add("Tenant", {"id": tid, "name": TENANT_NAMES[tid], "sector": sector},
            {"name": ref("Data Awal", f"B{r}"), "sector": ref("Data Awal", f"C{r}")})

    # Komoditas
    add("Komoditas", {"id": "hsd", "name": "High speed diesel (HSD)", "cargo_form": "CC", "density_t_m3": 0.832},
        {"density_t_m3": ref("Model", "AA24") + " (832 kg/m³)"})
    add("Komoditas", {"id": "aluminium", "name": "Aluminium", "cargo_form": "PK",
                      "note": "Volume inbound didefinisikan dalam TEU (Data Awal!H6:J6); data massa jenis kosong."},
        {"name": ref("Data Awal", "F6")})
    add("Komoditas", {"id": "bijih_nikel", "name": "Bijih nikel", "cargo_form": "CK",
                      "stowage_factor_m3_t": b.num("Muatan new", "D42"), "density_t_m3": 1 / b.num("Muatan new", "D42")},
        {"stowage_factor_m3_t": ref("Muatan new", "D42"), "density_t_m3": "1 / Muatan new!D42"})
    add("Komoditas", {"id": "gandum", "name": "Gandum", "cargo_form": "CK",
                      "stowage_factor_m3_t": b.num("Muatan new", "D48"), "density_t_m3": 1 / b.num("Muatan new", "D48")},
        {"stowage_factor_m3_t": ref("Muatan new", "D48"), "density_t_m3": "1 / Muatan new!D48"})
    add("Komoditas", {"id": "pupuk_karung", "name": "Pupuk dalam karung", "cargo_form": "GC", "density_t_m3": 0.75,
                      "note": "Karung 90 × 56 cm, 50 kg (Muatan new!D57:D61), tinggi & massa jenis kosong; massa "
                              "jenis 0,75 t/m³ = asumsi v2 (perlu konfirmasi)."},
        {"density_t_m3": "asumsi v2 (Muatan new!C53:E61 kosong)"})
    add("Komoditas", {"id": "baja_ringan", "name": "Baja ringan", "cargo_form": "PK",
                      "note": "Volume outbound dalam TEU: 1 TEU aluminium = 2 TEU baja ringan (Data Awal!F15)."},
        {"name": ref("Data Awal", "D15")})
    add("Komoditas", {"id": "nickel_pig_iron", "name": "Nickel pig iron (jumbo bag)", "cargo_form": "GC",
                      "stowage_factor_m3_t": b.num("Muatan new", "J42"), "density_t_m3": 1 / b.num("Muatan new", "J42"),
                      "note": "Jumbo bag 1 × 1 × 1,1 m (Muatan new!J44:J47); 'kapasitas 1 karung' J48 = SF / volume "
                              "(satuan tidak konsisten, tidak dipakai)."},
        {"stowage_factor_m3_t": ref("Muatan new", "J42"), "density_t_m3": "1 / Muatan new!J42"})
    add("Komoditas", {"id": "makanan_ringan", "name": "Makanan ringan (kardus)", "cargo_form": "PK",
                      "density_t_m3": 0.5, "packaging.kind": "kardus", "packaging.length_m": b.num("Muatan new", "J57"),
                      "packaging.width_m": b.num("Muatan new", "J58"), "packaging.height_m": b.num("Muatan new", "J59"),
                      "packaging.weight_kg": b.num("Muatan new", "J61")},
        {"density_t_m3": "Muatan new!J60:J61 (500 kg / 1 m³)"})
    pack_refs = {"length_m": ref("Muatan new", "J57"), "width_m": ref("Muatan new", "J58"),
                 "height_m": ref("Muatan new", "J59"), "weight_kg": ref("Muatan new", "J61")}

    # Pelabuhan
    for pid, (sh, col, dist_cell, trow, country, kind) in PORTS.items():
        berth = b.num(sh, f"{col}7")
        loa = b.num(sh, f"{col}8")
        prod = b.num(sh, f"{col}9")
        form = b.v(sh, f"{col}5")
        # LOA Max: dipakai hanya bila batas eksplisit (bukan = panjang dermaga / 0,85·dermaga, bukan 40 m salah; A45)
        explicit = not (abs(loa - berth) < 1e-9 or abs(loa - 0.85 * berth) < 1e-6 or loa <= 40)
        cls = CLASS[str(b.v("Tarif Pelabuhan Baru", f"E{trow}")).strip()]
        name = re.sub(r"\s+", " ", str(b.v(sh, f"{col}4"))).strip()
        add("Pelabuhan", {
            "id": pid, "jarak_nm": b.num("Rute", dist_cell), "name": name, "country": country, "kind": kind,
            "terminal_type": {"CC": "Curah Cair", "PK": "Petikemas", "CK": "Curah Kering", "GC": "General Cargo"}[form],
            "max_draft_m": b.num(sh, f"{col}6"), "max_loa_m": loa if explicit else None, "longest_berth_m": berth,
            "productivity.mode": "per_equipment", "productivity.value": prod,
            "productivity.equipment_count": int(b.num(sh, f"{col}10")),
            "productivity.unit": "TEU/h" if form == "PK" else "t/h", "tariff_class": cls, "berth_type": "beton",
            "note": None if explicit else f"LOA Max {loa:g} m di {sh}!{col}8 bukan batas eksplisit (= panjang dermaga "
                                          "/ 0,85·dermaga / data salah); kelayakan memakai dermaga ≥ 0,85·LOA (A45).",
        }, {"jarak_nm": ref("Rute", dist_cell), "name": ref(sh, f"{col}4"), "terminal_type": ref(sh, f"{col}5"),
            "max_draft_m": ref(sh, f"{col}6"), "longest_berth_m": ref(sh, f"{col}7"),
            "max_loa_m": ref(sh, f"{col}8"),
            "productivity": f"{sh}!{col}9 × {col}10 (Excel: payload / (prod × jumlah alat) + AT+WT+IT)",
            "tariff_class": ref("Tarif Pelabuhan Baru", f"E{trow}")})

    # Kapal
    ship_id: dict[str, str] = {}
    for code, r in SHIP_ROWS.items():
        form = code[:2]
        name = str(b.v("Data Kapal", f"C{r}")).strip()
        sid = f"ship.{slug(name)}"
        ship_id[code] = sid
        payload = b.num("Data Kapal", f"K{r}")
        ae = b.v("Data Kapal", f"P{r}")
        sfoc_me = b.num("Model", "AA20") * 1000 * HP_PER_KW  # kg/HP/jam → g/kWh
        sfoc_ae = b.num("Model", "AA21") * 1000 * HP_PER_KW
        teu = None
        if form == "PK" and code != "PK1":
            teu = int(payload)  # PK2–PK5: kolom Payload berisi kapasitas TEU
        vals = {
            "id": sid, "name": name, "ship_type": SHIP_TYPE[form], "imo": str(b.v("Data Kapal", f"E{r}")),
            "classification": b.v("Data Kapal", f"F{r}"), "loa_m": b.num("Data Kapal", f"G{r}"),
            "beam_m": b.num("Data Kapal", f"H{r}"), "draft_m": b.num("Data Kapal", f"J{r}"),
            "depth_m": b.num("Data Kapal", f"I{r}"), "speed_kn": b.num("Data Kapal", f"N{r}"),
            "dwt_t": b.num("Data Kapal", f"L{r}"), "payload_t": None if form == "PK" else payload, "teu_capacity": teu,
            "gt": b.num("Data Kapal", f"M{r}"), "me_kw": b.num("Data Kapal", f"O{r}") / HP_PER_KW,
            "ae_kw": float(ae) / HP_PER_KW if isinstance(ae, int | float) else None,
            "sfoc_me_g_kwh": sfoc_me, "sfoc_ae_g_kwh": sfoc_ae,
            "note": f"Opsi {code} (Model!D3:W3)." + (
                " Payload Data Kapal!K9 = 60 % DWT dalam ton dipakai Excel sebagai kapasitas TEU (A37); kapasitas TEU "
                "v2 = bawaan ⌊0,85·DWT/20⌋." if code == "PK1" else "") + (
                " Daya AE kosong → 50 % daya ME (params.ae_me_power_ratio)." if ae is None else ""),
        }
        refs = {k: ref("Data Kapal", f"{c}{r}") for k, c in (
            ("name", "C"), ("imo", "E"), ("classification", "F"), ("loa_m", "G"), ("beam_m", "H"), ("depth_m", "I"),
            ("draft_m", "J"), ("dwt_t", "L"), ("gt", "M"), ("speed_kn", "N"))}
        refs |= {"me_kw": ref("Data Kapal", f"O{r}") + " HP ÷ 1,341 (Model!AA18)",
                 "sfoc_me_g_kwh": "Model!AA20 kg/HP/jam × 1,341", "sfoc_ae_g_kwh": "Model!AA21 kg/HP/jam × 1,341"}
        if ae is not None:
            refs["ae_kw"] = ref("Data Kapal", f"P{r}") + " HP ÷ 1,341"
        if form != "PK":
            refs["payload_t"] = ref("Data Kapal", f"K{r}")
        elif teu:
            refs["teu_capacity"] = ref("Data Kapal", f"K{r}") + " (kolom Payload berisi TEU)"
        add("Kapal", vals, refs)

    # TCH (sheet TCH K21: ukuran & tarif per hari)
    def tch(code: str, rows: range, size_col: str, rate_col: str, label_col: str | None = None) -> None:
        for r in rows:
            size, rate = b.v("TCH", f"{size_col}{r}"), b.v("TCH", f"{rate_col}{r}")
            if not isinstance(size, int | float) or not isinstance(rate, int | float):
                continue
            label = b.v("TCH", f"{label_col}{r}") if label_col else None
            add(TCH, {"ship_type": code, "label": label, "size": float(size), "usd_per_day": float(rate),
                      "note": f"TCH!{size_col}{r}, {rate_col}{r}"})

    tch("general_cargo_ship", range(6, 11), "B", "D")
    tch("container_ship", range(30, 38), "B", "C")
    tch("bulk_carrier", range(56, 65), "C", "D", "B")
    tch("tanker", range(80, 85), "C", "D", "B")

    # Alat BM (Model!HB5:HG7 MLA → jetty CC, HB13:HG15 HMC → MP); harga Rp → USD dengan kurs Model!AA32
    usd = b.num("Model", "AA32")
    for r in (5, 6, 7):
        name = str(b.v("Model", f"HB{r}"))
        p = b.num("Model", f"HE{r}")
        add("Alat BM", {"id": f"eq.{slug(name)}", "name": name, "kind": "MLA", "terminal_id": "CC",
                        "price_usd": b.num("Model", f"HC{r}") / usd, "productivity.CC.unload": p,
                        "productivity.CC.load": p, "productivity.CC.unit": "t/h",
                        "note": f"Harga Rp {b.num('Model', f'HC{r}'):,.0f} (Model!HC{r}) ÷ kurs Model!AA32."},
            {"name": ref("Model", f"HB{r}"), "price_usd": ref("Model", f"HC{r}"),
             "productivity": ref("Model", f"HE{r}")})
    for r in (13, 14, 15):
        name = str(b.v("Model", f"HB{r}"))
        ck, gc, pk = b.num("Model", f"HE{r}"), b.num("Model", f"HF{r}"), b.num("Model", f"HG{r}")
        add("Alat BM", {"id": f"eq.{slug(name)}", "name": name, "kind": "HMC", "terminal_id": "MP",
                        "price_usd": b.num("Model", f"HC{r}") / usd,
                        "productivity.CK.unload": ck, "productivity.CK.load": ck, "productivity.CK.unit": "t/h",
                        "productivity.GC.unload": gc, "productivity.GC.load": gc, "productivity.GC.unit": "t/h",
                        "productivity.PK.unload": pk, "productivity.PK.load": pk, "productivity.PK.unit": "box/h",
                        "note": f"Harga Rp {b.num('Model', f'HC{r}'):,.0f} (Model!HC{r}) ÷ kurs Model!AA32."},
            {"name": ref("Model", f"HB{r}"), "price_usd": ref("Model", f"HC{r}"),
             "productivity": f"Model!HE{r}:HG{r} (CK t/j, GC t/j, PK box/j)"})

    # Terminal KEK (Model!AA34 unit panjang tambatan, AE18 lebar, AE20/AE21 harga, IH38/IH43 lebar trestle)
    plan_eq = {"MP": f"eq.{slug(str(b.v('Model', 'GB57')))}", "CC": f"eq.{slug(str(b.v('Model', 'GB58')))}"}
    # label Model!GA57/GA58 tertukar (MLA untuk "MP", HMC untuk "CC", A42): alat mengikuti jenis terminal
    plan_eq = {"MP": next(e for e in plan_eq.values() if "hmc" in e), "CC": next(e for e in plan_eq.values()
                                                                                if "mla" in e)}
    add("Terminal KEK", {"id": "MP", "alat_rencana": plan_eq["MP"], "max_per_berth": 3,
                         "name": "Dermaga multipurpose", "cargo_forms": ["PK", "GC", "CK"],
                         "berth_unit_length_m": b.num("Model", "AA34"), "berth_width_m": b.num("Model", "AE18"),
                         "equipment_kind": "HMC", "berth_layout": "quay", "trestle_width_m": b.num("Model", "IH43"),
                         "berth_price_key": "dermaga_multipurpose"},
        {"berth_unit_length_m": ref("Model", "AA34"), "berth_width_m": ref("Model", "AE18"),
         "trestle_width_m": ref("Model", "IH43"), "berth_price_key": "Model!GB19 = n × AE18 × AA34 × AE20 (Rp/m²)",
         "max_per_berth": "Model!HL13:HL21 (maks 3 per rentang LOA)"})
    add("Terminal KEK", {"id": "CC", "alat_rencana": plan_eq["CC"], "max_per_berth": 3, "name": "Jetty curah cair",
                         "cargo_forms": ["CC"], "berth_unit_length_m": b.num("Model", "AA34"),
                         "berth_width_m": b.num("Model", "AE18"), "equipment_kind": "MLA", "berth_layout": "jetty",
                         "trestle_width_m": b.num("Model", "IH38"), "berth_price_key": "jetty_curah_cair"},
        {"berth_unit_length_m": ref("Model", "AA34"), "berth_width_m": ref("Model", "AE18"),
         "trestle_width_m": ref("Model", "IH38"), "berth_price_key": "Model!GB18 = n × AE21 (Rp/jetty)",
         "max_per_berth": "Model!HJ5:HJ7"})

    # Batimetri (Model!IC20:ID39, peta navigasi; titik 0 m = asumsi)
    add("Batimetri", {"distance_m": 0.0, "depth_m": 0.0, "note": "asumsi v2: garis pantai (titik pertama K21 185 m)"},
        {"distance_m": "asumsi", "depth_m": "asumsi"})
    for r in range(20, 40):
        add("Batimetri", {"distance_m": b.num("Model", f"IC{r}"), "depth_m": b.num("Model", f"ID{r}")},
            {"distance_m": ref("Model", f"IC{r}"), "depth_m": ref("Model", f"ID{r}")})

    # Muatan
    for fid, ten, direction, com, form, unit, port, code, _mrow, src in FLOWS:
        vals: dict[str, Any] = {"id": fid, "port_id": port, "kapal_rencana": ship_id[code], "tenant_id": ten,
                                "direction": direction, "commodity_id": com, "cargo_form": form, "unit": unit}
        refs: dict[str, str] = {"kapal_rencana": f"Model!GB50:GC54 ({code})"}
        if isinstance(src, int):
            r = src
            vals |= {"volume.mode": "independent", "volume.start_year": int(b.num("Data Awal", f"D{r}")),
                     "volume.initial": b.num("Data Awal", f"H{r}"), "volume.maximum": b.num("Data Awal", f"I{r}"),
                     "volume.growth_rate": b.num("Data Awal", f"K{r}")}
            refs |= {"volume.start_year": ref("Data Awal", f"D{r}"), "volume.initial": ref("Data Awal", f"H{r}"),
                     "volume.maximum": ref("Data Awal", f"I{r}"), "volume.growth_rate": ref("Data Awal", f"K{r}")}
        else:
            basis, ratio, cell = src
            vals |= {"volume.mode": "ratio", "volume.basis_flow_id": basis, "volume.ratio": ratio}
            refs |= {"volume.ratio": cell}
        add("Muatan", vals, refs)

    # Fase (Note!A3: fasilitas per 5-10-20 tahun)
    for name, s, e in (("pendek", 1, 5), ("menengah", 6, 10), ("panjang", 11, 20)):
        add("Fase", {"name": name, "start_year": s, "end_year": e}, {"name": "Note!A3 (per 5-10-20 tahun)"})

    # Asumsi
    for a in ASSUMPTIONS:
        add("Asumsi", a)

    # Kasus (jalur → nilai, sel)
    kasus: dict[str, tuple[Any, str]] = {
        "meta.id": ("k21-gresik", ""), "meta.name": ("K21 — KEK Gresik", ""),
        "meta.kek_name": ("KEK Gresik", ""), "meta.kek_port_name": ("TERSUS KEK Gresik", "Rute!C13"),
        "meta.location": ("Gresik, Jawa Timur", ""),
        "meta.description": ("Tugas Perencanaan Transportasi Laut Kelompok 21 (Thoriq Akbar Maulana), Teknik "
                             "Transportasi Laut ITS, 2023. Uji kedua v2 (Tahap 12b), masuk lewat template standar.", ""),
        "meta.extracted_at": (dt.date.today().isoformat(), ""),
        "horizon.years": (20, "Proyeksi!C5:V5"),
        "params.at_hours": (0, "Model!AA33 (AT+WT+IT digabung, A39)"),
        "params.wt_hours": (0, "Model!AA33 (AT+WT+IT digabung, A39)"),
        "params.it_hours": (b.num("Model", "AA33"), "Model!AA33 = AT+WT+IT 4 jam di tambatan"),
        "params.working_days_per_year": (b.num("Model", "AA35"), "Model!AA35"),
        "params.commission_days": (b.num("Model", "AA35"), "Model!AA35"),
        "params.bor_max": (b.num("Model", "CA71"), "Model!CA71"),
        "params.mcr": (b.num("Model", "AA19"), "Model!AA19"),
        "params.fuel_share_me_sea": (b.num("Model", "AA26"), "Model!AA26"),
        "params.fuel_share_me_port": (b.num("Model", "AA27"), "Model!AA27"),
        "params.fuel_share_ae_sea": (b.num("Model", "AA28"), "Model!AA28"),
        "params.fuel_share_ae_port": (b.num("Model", "AA29"), "Model!AA29"),
        "params.fuels[MFO].price_rp_per_l": (b.num("Model", "AA30"), "Model!AA30"),
        "params.fuels[MFO].density_kg_m3": (b.num("Model", "AA22"), "Model!AA22"),
        "params.fuels[HSD].price_rp_per_l": (b.num("Model", "AA31"), "Model!AA31"),
        "params.fuels[HSD].density_kg_m3": (b.num("Model", "AA24"), "Model!AA24"),
        "params.me_fuel": ("MFO", "Model!AB13 (ME × L/ton MFO AA23)"),
        "params.ae_fuel": ("HSD", "Model!AB13 (AE × L/ton HSD AA25)"),
        "params.usd_rate": (b.num("Model", "AA32"), "Model!AA32"),
        "params.discount_rate": (b.num("Model", "AE19"), "Model!AE19 WACC (PV Excel memakai FZ3 = 2 %, A36)"),
        "params.container.inner_length_m": (b.num("Muatan new", "O14"), "Muatan new!O14"),
        "params.container.inner_width_m": (b.num("Muatan new", "O15"), "Muatan new!O15"),
        "params.container.inner_height_m": (b.num("Muatan new", "O16"), "Muatan new!O16"),
        "kek_site.name": ("TERSUS KEK Gresik", "Fasilitas Perairan!W3"),
        "kek_site.waterside.exposure": ("terlindungi", "Fasilitas Perairan!X4"),
        "kek_site.waterside.cross_current_kn": (0.267, "Fasilitas Perairan!D16"),
        "kek_site.waterside.depth_factor_of_draft": (1.2, "Model!IG33 = T·(1+20%) (Note!K6)"),
        "kek_site.waterside.depth_rule": ("factor", "Model!IG33"),
        "storage.inbound_share": (0.5, "Note!A11"),
        "storage.outbound_share": (1.0, "Note!A12"),
        "plans[0].id": ("k21-excel", ""),
        "plans[0].name": ("Rencana K21 (Dec var HASIL 1)", "Model!GA48:GC61"),
        "plans[0].description": ("Kapal & alat terpilih di sheet Model K21 (Dec var HASIL 1, = isian Model!D4:W13). "
                                 "Dihitung ulang dengan engine v2 berbeda karena koreksi audit A35+.", ""),
        "plans[0].waterside_mode": ("trestle", "Model!GB60:GB61"),
        "plans[0].staging": ("phase", "Model!CC102:CC125 (tahapan jangka)"),
    }
    lanjutan: list[tuple[str, Any, str]] = [
        ("unit_prices[dermaga_multipurpose].unit", "m²", "Model!AE20 Rp/m²"),
        ("unit_prices[dermaga_multipurpose].price_rp", b.num("Model", "AE20"), "Model!AE20"),
        ("unit_prices[jetty_curah_cair].price_rp", b.num("Model", "AE21"), "Model!AE21"),
        ("unit_prices[trestle].price_rp", b.num("Model", "II10"), "Model!II10"),
        ("unit_prices[dredging].price_rp", b.num("Model", "II11"), "Model!II11"),
        ("tariffs.classes[3].bm_domestic_rp_per_teu", b.num("Tarif Pelabuhan Baru", "N8"),
         "Tarif Pelabuhan Baru!N8 (Malili, kelas III, Rp/box)"),
    ]
    # aturan alat per LOA (Model!HI5:HL21): CC/GC/CK < 150 → 1, < 225 → 2, < 500 → 3 (PK < 100/150/500 sama untuk
    # rencana K21: kapal terpanjang MP 189,99 m); band ke-4 ≥ 500 m = 3
    bands = [(0, 150, 1), (150, 225, 2), (225, 500, 3), (500, None, 3)]
    for i, (lo, hi, n) in enumerate(bands):
        lanjutan += [(f"equipment_rules.loa_bands[{i}].loa_min_m", lo, "Model!HJ13:HJ15"),
                     (f"equipment_rules.loa_bands[{i}].loa_max_m", hi, "Model!HK13:HK15"),
                     (f"equipment_rules.loa_bands[{i}].per_berth", n, "Model!HL13:HL15")]
    return tables, kasus, lanjutan, pack_refs, ship_id


ASSUMPTIONS = [
    {"id": "it_hours", "topic": "AT + WT + IT", "status": "asumsi",
     "text": "K21 hanya memberi AT+WT+IT = 4 jam (Model!AA33) dan menambahkannya di pelabuhan asal/tujuan dan di KEK. "
             "v2: seluruhnya idle time di tambatan KEK (it_hours = 4, at = wt = 0), dihitung sekali per call (A39)."},
    {"id": "port_loa", "topic": "LOA maks pelabuhan", "status": "perlu_konfirmasi",
     "text": "LOA Max pelabuhan yang sama dengan panjang dermaga (Malili, Bungkutoko, Lok Tuan), 0,85 × dermaga (Ambon), "
             "atau 40 m (Tokyo, Pasir Panjang — tak masuk akal untuk terminal petikemas) tidak dipakai sebagai batas; "
             "kelayakan memakai dermaga terpanjang ≥ 0,85·LOA (A45)."},
    {"id": "pk1_teu", "topic": "Kapasitas TEU SJW Trans (PK1)", "status": "perlu_konfirmasi",
     "text": "Data Kapal!K9 berisi 60 % DWT (2.466 ton) sedangkan PK2–PK5 berisi kapasitas TEU; v2 memakai kapasitas TEU "
             "bawaan ⌊0,85·DWT/20⌋ = 174 TEU (A37)."},
    {"id": "sfoc", "topic": "SFOC", "status": "perlu_konfirmasi",
     "text": "SFOC tetap 0,18 kg/HP/jam ME dan 0,045 kg/HP/jam AE (Model!AA20:AA21) = 241,4 dan 60,3 g/kWh di semua kapal; "
             "SFOC AE jauh di bawah nilai umum (±200 g/kWh)."},
    {"id": "pupuk_density", "topic": "Massa jenis pupuk karung", "status": "perlu_konfirmasi",
     "text": "Muatan new!C53:E61 hanya berisi dimensi & berat karung; massa jenis 0,75 t/m³ diasumsikan untuk gudang GC."},
    {"id": "kek_port_charges", "topic": "Jasa kepelabuhanan di KEK", "status": "asumsi",
     "text": "K21 mengenakan tarif labuh/tambat/pandu/tunda & B/M di pelabuhan KEK (Tarif Pelabuhan Baru!B17:N26). v2: "
             "TERSUS milik sendiri tanpa jasa kepelabuhanan (kek_site.port_charges = none, keputusan K15) (A43)."},
    {"id": "acuan_k15", "topic": "Data dari acuan K15", "status": "asumsi",
     "text": "Tidak ada di K21 sehingga diambil dari K15: tarif per kelas (sama dengan tabel Tarif Pelabuhan Baru!S6:AC11), "
             "rentang GT tunda, parameter penyimpanan & alat lapangan, harga satuan selain dermaga/jetty/trestle/keruk, "
             "umur ekonomis, eskalasi, kondisi perairan selain keterlindungan & arus melintang."},
    {"id": "bathymetry", "topic": "Batimetri tapak", "status": "dari_excel",
     "text": "Profil jarak–kedalaman Model!IC20:ID39 (peta navigasi, Note!K7) + titik garis pantai (0 m, 0 m) asumsi. "
             "Excel memakai regresi linier jarak = 33,826·D + 215,13 (Model!IH33); v2 interpolasi profil (A44)."},
    {"id": "berth_types", "topic": "Tipe tambatan pelabuhan", "status": "asumsi",
     "text": "Tarif tambat K21 tidak membedakan beton/dolphin; semua pelabuhan diisi beton."},
]


# ───────────────────────────────────────────────────────────────────────────────────────────────
def fill_template(base: Case, tables, kasus, lanjutan) -> bytes:
    blank, _ = write_template(base)
    wb = openpyxl.load_workbook(io.BytesIO(blank))
    for sheet, rows in v2_tables(tables).items():  # template versi 2 (Tahap 14b)
        ws = wb[sheet]
        head = {c.value: c.column for c in ws[1] if c.value}
        for r in range(FIRST_ROW, ws.max_row + 1):  # prefill acuan (Fase) dibersihkan
            for c in range(1, ws.max_column + 1):
                ws.cell(r, c).value = None
        for i, (vals, _) in enumerate(rows):
            for k, v in vals.items():
                if k not in head:
                    raise KeyError(f"{sheet}: kolom '{k}' tidak ada di template")
                ws.cell(FIRST_ROW + i, head[k], ";".join(v) if isinstance(v, list) else v)
    ws = wb[KASUS]
    rows_of = {ws.cell(r, 1).value: r for r in range(FIRST_ROW, ws.max_row + 1)}
    for path, (v, _) in kasus.items():
        if path not in rows_of:
            raise KeyError(f"Kasus: jalur '{path}' tidak ada")
        ws.cell(rows_of[path], 2, v)
    ws = wb[LANJUTAN]
    for i, (path, v, cell) in enumerate(lanjutan, FIRST_ROW):
        ws.cell(i, 1, path)
        ws.cell(i, 2, v)
        ws.cell(i, 3, f"K21: {cell}")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def attach_refs(case: Case, tables, kasus, lanjutan, pack_refs) -> Case:
    d = case.model_dump(mode="json")
    by_id = {sec: {x.get("id"): x for x in d[sec]} for sec in ("tenants", "commodities", "ports", "ships",
                                                                "equipment", "flows")}
    by_id["terminals"] = {x["id"]: x for x in d["kek_site"]["terminals"]}
    sec_of = {"Tenant": "tenants", "Komoditas": "commodities", "Pelabuhan": "ports", "Kapal": "ships",
              "Alat BM": "equipment", "Muatan": "flows", "Terminal KEK": "terminals"}
    for sheet, sec in sec_of.items():
        for vals, refs in tables.get(sheet, []):
            obj = by_id[sec][vals["id"]]
            for k, cell in refs.items():
                if k.startswith("volume."):
                    obj["volume"].setdefault("refs", {})[k.removeprefix("volume.")] = cell
                elif k in ("kapal_rencana",):
                    continue
                else:
                    obj.setdefault("refs", {})[k] = cell
    mr = next(c for c in d["commodities"] if c["id"] == "makanan_ringan")
    mr["packaging"]["refs"] = pack_refs
    for i, (_, refs) in enumerate(tables.get("Batimetri", [])):
        d["kek_site"]["bathymetry"][i]["refs"] = refs
    plan = d["plans"][0]
    plan["refs"] = {"ship_by_flow": "Model!GB50:GC54 (= Model!D4:W13)", "MP": "Model!GB57 (label tertukar, A42)",
                    "CC": "Model!GB58 (label tertukar, A42)", "waterside_mode": "Model!GB60:GB61"}
    for path, (_, cell) in kasus.items():
        if cell and not path.startswith("plans"):
            for parent, key, _ in resolve(d, path):
                parent.setdefault("refs", {})[str(key)] = cell
    for path, _, cell in lanjutan:
        for parent, key, _ in resolve(d, path):
            parent.setdefault("refs", {})[str(key)] = cell
    d["kek_site"]["bathymetry_source"] = "peta_navigasi"
    d["meta"]["source_files"] = ["KELOMPOK 21_…_Perhitungan.xlsx", "KELOMPOK 21_…_Laporan.pdf",
                                 "KELOMPOK 21_…_LAYOUT.pdf", "KELOMPOK 21_…_PPT.pptx"]
    for t in d["ship_types"]:
        for p in t["tch_points"]:
            if p.get("note", "").startswith("TCH!"):
                p["refs"] = {"size": p["note"].split(", ")[0], "usd_per_day": "TCH!" + p["note"].split(", ")[1]}
                p["note"] = None
    return Case.model_validate(d)


# ───────────────────────────────────────────────────────────────────────────────────────────────
# angka kunci Excel (pembanding per mata rantai)
# ───────────────────────────────────────────────────────────────────────────────────────────────
GOLDEN = {  # var: (sel awal baris flow pertama, kolom awal, satuan, affected_by)
    "demand": ("Model", 7, "BB", "satuan flow/th", []),
    "frequency": ("Model", 46, "BB", "call/th", ["A37"]),
    "cargo_per_call": ("Model", 85, "BB", "ton|TEU/call", ["A37"]),
    "fleet": ("Model", 59, "BB", "unit", ["A37", "A38", "A39", "A40"]),
    "sea_time_h": ("Model", 191, "BB", "jam/voyage", ["A40"]),
    "rtd_h": ("Model", 204, "BB", "jam", ["A37", "A39", "A40"]),
    "rtd_days": ("Model", 217, "BB", "hari (ROUNDUP)", ["A37", "A38", "A39", "A40"]),
    "ship_days_kek": ("Model", 35, "CC", "hari/th", ["A37", "A40"]),
    "fuel_cost": ("Model", 81, "DC", "Rp/th", ["A37", "A39", "A40"]),
    "port_cost": ("Model", 59, "EC", "Rp/th", ["A37", "A40", "A43"]),
    "tch": ("Model", 7, "FC", "Rp/th", ["A40", "A47"]),
    "chc": ("Model", 20, "FC", "Rp/th", ["A35", "A37", "A43"]),
}


def golden(b: Book, ship_id: dict[str, str]) -> dict:
    out: dict[str, Any] = {"source": "KELOMPOK 21_…_Perhitungan.xlsx", "extracted_at": dt.date.today().isoformat(),
                           "flows": [f[0] for f in FLOWS], "series": {}, "terminal": {}, "scalars": {}}
    for var, (sh, r0, c0, unit, aff) in GOLDEN.items():
        out["series"][var] = {"unit": unit, "affected_by": aff, "ref": f"{sh}!{c0}{r0}:…",
                              "values": {f[0]: b.row(sh, r0 + i, c0, 20) for i, f in enumerate(FLOWS)}}
    term = {"n_berth.CC": (74, ["A41"]), "n_berth.MP": (83, ["A37", "A41"]), "n_equip.CC": (120, ["A41", "A48"]),
            "n_equip.MP": (121, ["A37", "A41", "A48"]), "bor.CC": (78, ["A41"]), "bor.MP": (87, ["A37", "A41"])}
    for k, (r, aff) in term.items():
        out["terminal"][k] = {"values": b.row("Model", r, "CC", 20), "ref": f"Model!CC{r}:CV{r}", "affected_by": aff}
    scal = {
        "discount_pv": ("FZ3", ["A36"]), "npv_shipping": ("GB13", ["A35", "A36", "A37", "A39", "A40", "A43", "A47"]),
        "npv_berth": ("GB22", ["A36", "A41"]), "npv_equipment": ("GB31", ["A36", "A41", "A48"]),
        "trestle_cost": ("GB34", ["A44"]), "total": ("GB36", ["A35", "A36", "A37", "A40", "A41", "A43", "A47", "A48"]),
        "trestle_len.CC": ("IG38", ["A44"]), "trestle_len.MP": ("IG43", ["A44"]),
        "depth_req.CC": ("IG33", []), "depth_req.MP": ("IG34", []),
        "optimasi_1": ("GB42", []), "optimasi_2": ("GB43", []), "optimasi_3": ("GB44", []),
    }
    for k, (c, aff) in scal.items():
        out["scalars"][k] = {"value": b.num("Model", c), "ref": f"Model!{c}", "affected_by": aff}
    out["plan"] = {f[0]: ship_id[f[7]] for f in FLOWS}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--template", type=Path, help="simpan template terisi ke file ini")
    a = ap.parse_args()
    b = Book(a.workbook)
    base = load_case(ACUAN)
    tables, kasus, lanjutan, pack_refs, ship_id = build(b)
    data = fill_template(base, tables, kasus, lanjutan)
    if a.template:
        a.template.write_bytes(data)
    case, warnings = read_template(data, base)
    for w in warnings:
        print("peringatan:", w, file=sys.stderr)
    case = attach_refs(case, tables, kasus, lanjutan, pack_refs)
    OUT_CASE.write_text(json.dumps(case.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
    OUT_GOLDEN.write_text(json.dumps(golden(b, ship_id), ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                          newline="\n")
    print(f"ok: {OUT_CASE.relative_to(V2)} ({len(case.flows)} flow, {len(case.ships)} kapal), "
          f"{OUT_GOLDEN.relative_to(V2)}")


if __name__ == "__main__":
    main()
