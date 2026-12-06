"""Ekstraksi workbook TPT Kelompok 24 (KEK Palu) lewat template standar Vesper (Tahap 12c, SPEC §4.11, §11.3).

Skrip sekali pakai (pola Tahap 12b): sel workbook K24 → template standar (template kosong acuan K15 + isi, termasuk
sheet opsional `TCH`, `Tarif`, `Tarif tunda`) → `read_template` (acuan K15 untuk bagian di luar template) → refs sel
sumber ditempel per field → kasus.

Rantai Excel yang dipakai = sheet `Model Hitung Baru` (dirujuk `Kesimpulan`), data dari `Data Pendukung`, `Data
Pelabuhan`, `Biaya Pelabuhan`. Sheet versi lama (`Model`, `Model Hitung`, `Model Awal`, `... (2)`, `TIME`) tidak dipakai.

Menghasilkan:
  1. cases/k24-palu.json                — input kasus (lolos validasi `Case`, refs = sel K24 asal)
  2. engine/tests/golden/k24_excel.json — angka kunci Excel K24 per mata rantai sebagai PEMBANDING (tiap seri ditandai
     `affected_by` = temuan audit A49+ yang membuatnya berbeda dari engine)
  3. (opsi --template PATH) template terisi yang dibaca, untuk diperiksa di Excel

Jalankan dari folder v2:
  uv run --project engine python tools/extract_k24.py "../referensi/K24/Perencanaan Transportasi Laut Kelompok 24 (2).xlsx"
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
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
    TARIF,
    TCH,
    TUNDA,
    read_template,
    v2_tables,
    write_template,
)

V2 = Path(__file__).resolve().parents[1]
OUT_CASE = V2 / "cases" / "k24-palu.json"
OUT_GOLDEN = V2 / "engine" / "tests" / "golden" / "k24_excel.json"
ACUAN = V2 / "cases" / "k15-batam.json"

M, DP, DPEL, BP = "Model Hitung Baru", "Data Pendukung", "Data Pelabuhan", "Biaya Pelabuhan"
SHEETS = (M, DP, DPEL, BP, "Kesimpulan (2)")
YEAR0 = "G"  # Model Hitung Baru: kolom G = tahun 1 … Z = tahun 20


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

    def row(self, sheet: str, row: int, c0: str = YEAR0, n: int = 20) -> list[float]:
        j = column_index_from_string(c0)
        out = []
        for k in range(n):
            x = self.v(sheet, f"{get_column_letter(j + k)}{row}")
            out.append(float(x) if isinstance(x, int | float) else 0.0)
        return out


def ref(sheet: str, coord: str) -> str:
    return f"{sheet}!{coord}"


# ───────────────────────────────────────────────────────────────────────────────────────────────
# pemetaan
# ───────────────────────────────────────────────────────────────────────────────────────────────
#: tenant: id → (baris Model Hitung Baru A4:A8, sektor)
TENANTS = {"indo": (4, "energi"), "okinawa": (5, "energi"), "hasta": (6, "pertanian"), "gajah": (7, "elektronik"),
           "gerai": (8, "pertambangan")}

#: pelabuhan: id → (kolom Data Pelabuhan, baris jarak & produktivitas Data Pendukung CN/DB, kelas tarif, negara, jenis,
#: satuan produktivitas, catatan)
PORTS = {
    "sgp_hsd": ("B", 8, 9, "sgp", "Singapura", "foreign", "t/h", "HSD: 12.000 m³/j × 0,89 t/m³ (Data Pendukung!DB9)"),
    "sgp_avtur": ("B", 9, 10, "sgp", "Singapura", "foreign", "t/h", "Avtur: 12.000 m³/j × 0,8 t/m³ (Data Pendukung!DB10)"),
    "bontang": ("D", 10, 11, "bontang", "Indonesia", "domestic", "t/h", None),
    "shanghai": ("E", 11, 12, "shanghai", "China", "foreign", "TEU/h", "box/kapal/jam; 1 box = 1 TEU (share_20ft acuan)"),
    "amamapare": ("F", 12, 13, "amamapare", "Indonesia", "domestic", "t/h", None),
    "balongan": ("K", 13, 14, "balongan", "Indonesia", "domestic", "t/h", "SBM; 7.500 m³/j × 0,89 t/m³ (Data Pendukung!DB14)"),
    "benoa": ("L", 14, 15, "benoa", "Indonesia", "domestic", "t/h", "6.000 m³/j × 0,8 t/m³ (Data Pendukung!DB15)"),
    "ambon": ("M", 15, 16, "ambon", "Indonesia", "domestic", "t/h", None),
    "priok": ("N", 16, 17, "priok", "Indonesia", "domestic", "TEU/h", "box/kapal/jam; 1 box = 1 TEU (share_20ft acuan)"),
    "tokyo": ("O", 17, 18, "tokyo", "Jepang", "foreign", "TEU/h", "box/kapal/jam; 1 box = 1 TEU (share_20ft acuan)"),
}
PORT_NAMES = {"sgp_hsd": "Jurong Port Universal Terminal (HSD)", "sgp_avtur": "Jurong Port Universal Terminal (Avtur)"}

#: flow: (id, tenant, arah, komoditas, bentuk, satuan, pelabuhan, kode kapal rencana, baris Model DC7:DC16, sumber)
FLOWS = [
    ("in.indo", "indo", "inbound", "hsd", "CC", "ton", "sgp_hsd", "PT 5", 7, 4),
    ("in.okinawa", "okinawa", "inbound", "avtur", "CC", "ton", "sgp_avtur", "PT 5", 8, 5),
    ("in.hasta", "hasta", "inbound", "pupuk_karung", "GC", "ton", "bontang", "GC 4", 9, 6),
    ("in.gajah", "gajah", "inbound", "komponen_elektronik", "PK", "TEU", "shanghai", "PK 5", 10, 7),
    ("in.gerai", "gerai", "inbound", "biji_tembaga", "CK", "ton", "amamapare", "DB 5", 11, 8),
    ("out.indo", "indo", "outbound", "hsd", "CC", "ton", "balongan", "PT 4", 12, ("in.indo", "R4")),
    ("out.okinawa", "okinawa", "outbound", "avtur", "CC", "ton", "benoa", "PT 4", 13, ("in.okinawa", "R5")),
    ("out.hasta", "hasta", "outbound", "pupuk_karung", "GC", "ton", "ambon", "GC 5", 14, ("in.hasta", "R6")),
    ("out.gajah", "gajah", "outbound", "alat_elektronik", "PK", "TEU", "priok", "PK 4", 15, ("in.gajah", "S7")),
    ("out.gerai", "gerai", "outbound", "kabel", "PK", "ton", "tokyo", "PK 4", 16, ("in.gerai", "S8")),
]
#: baris demand Excel (Model Hitung Baru) per flow, urutan FLOWS
DEMAND_ROWS = [16, 17, 18, 19, 20, 30, 31, 32, 33, 34]

SHIP_TYPE = {"PT": "tanker", "GC": "general_cargo_ship", "PK": "container_ship", "DB": "bulk_carrier"}
#: Data Pendukung X12:AP31 ("DATA KAPAL TERPAKAI", Kode_Kapal_Baru); PT 2 tanpa kecepatan → tidak dipakai
SHIP_ROWS = range(12, 32)
#: TCH (Data Pendukung AU:AW): baris titik per tipe (Range DWT min, tarif); regresi Excel = titik (min, tarif)
TCH_ROWS = {"tanker": range(14, 18), "general_cargo_ship": range(25, 30), "container_ship": range(36, 44),
            "bulk_carrier": range(54, 58)}
TCH_LABELS = {"tanker": ("Handysize", "MR", "LR1", "LR2")}


def sid(code: str) -> str:
    return f"ship.{code.lower().replace(' ', '')}"


def build(b: Book) -> tuple:
    tables: dict[str, list[tuple[dict, dict]]] = {}

    def add(sheet: str, values: dict, refs: dict | None = None) -> None:
        tables.setdefault(sheet, []).append((values, refs or {}))

    # Tenant
    for tid, (r, sector) in TENANTS.items():
        add("Tenant", {"id": tid, "name": str(b.v(M, f"A{r}")).replace("PT. ", "PT "), "sector": sector},
            {"name": ref(M, f"A{r}"), "sector": ref(M, f"B{r}")})

    # Komoditas (massa jenis = konversi muatan Model Hitung Baru!DD7:DD16)
    add("Komoditas", {"id": "hsd", "name": "High speed diesel (HSD)", "cargo_form": "CC",
                      "density_t_m3": b.num(M, "DD7")}, {"density_t_m3": ref(M, "DD7")})
    add("Komoditas", {"id": "avtur", "name": "Avtur", "cargo_form": "CC", "density_t_m3": b.num(M, "DD8")},
        {"density_t_m3": ref(M, "DD8")})
    add("Komoditas", {"id": "pupuk_karung", "name": "Pupuk dalam karung", "cargo_form": "GC",
                      "density_t_m3": b.num(M, "DD9"), "stowage_factor_m3_t": 1 / b.num(M, "DD9")},
        {"density_t_m3": ref(M, "DD9") + " (= 1/1,5)", "stowage_factor_m3_t": "1 / " + ref(M, "DD9")})
    add("Komoditas", {"id": "komponen_elektronik", "name": "Komponen elektronik", "cargo_form": "PK",
                      "note": "Volume dalam TEU (Model Hitung Baru!I7:J7)."}, {"name": ref(M, "G7")})
    add("Komoditas", {"id": "biji_tembaga", "name": "Bijih tembaga", "cargo_form": "CK", "density_t_m3": b.num(M, "DD11"),
                      "stowage_factor_m3_t": 1 / b.num(M, "DD11")},
        {"density_t_m3": ref(M, "DD11"), "stowage_factor_m3_t": "1 / " + ref(M, "DD11")})
    add("Komoditas", {"id": "alat_elektronik", "name": "Alat elektronik", "cargo_form": "PK",
                      "note": "Volume dalam TEU: 1 TEU komponen = 0,5 TEU alat elektronik (Model Hitung Baru!R7:S7)."},
        {"name": ref(M, "P7")})
    d_roll, w_roll = b.num(M, "BG31"), b.num(M, "BG32")
    m_roll = b.num(M, "BG33") * 1000
    add("Komoditas", {"id": "kabel", "name": "Kabel tembaga (gulungan)", "cargo_form": "PK",
                      "density_t_m3": m_roll / 1000 / (d_roll * d_roll * w_roll), "packaging.kind": "gulungan",
                      "packaging.length_m": d_roll, "packaging.width_m": w_roll, "packaging.height_m": d_roll,
                      "packaging.weight_kg": m_roll,
                      "note": "Gulungan Ø 1,92 m × lebar 1,2 m (Model Hitung Baru!BE31:BE33), berat 50 % × 5.595 kg; "
                              "kemasan = kotak pembungkus. 1 t bijih tembaga = 0,7 t kabel (S8)."},
        {"density_t_m3": "berat ÷ kotak pembungkus (Model Hitung Baru!BG31:BG33)"})
    pack_refs = {"length_m": ref(M, "BG31"), "width_m": ref(M, "BG32"), "height_m": ref(M, "BG31"),
                 "weight_kg": ref(M, "BG33") + " = 50 % × BE33"}

    # Pelabuhan (Data Pelabuhan: kedalaman 5, LOA maks 6, panjang dermaga 8; Data Pendukung: jarak CN, prod DB)
    for pid, (col, rd, rp, cls, country, kind, unit, note) in PORTS.items():
        depth = b.num(DPEL, f"{col}5")
        berth = b.v(DPEL, f"{col}8")
        name = PORT_NAMES.get(pid) or " ".join(str(b.v(DPEL, f"{col}3")).split())
        add("Pelabuhan", {
            "id": pid, "jarak_nm": b.num(DP, f"CN{rd}"), "name": name, "country": country, "kind": kind,
            "terminal_type": {"t/h": "Curah/GC", "TEU/h": "Petikemas"}[unit],
            "max_draft_m": 0.9 * depth, "max_loa_m": b.num(DPEL, f"{col}6"),
            "longest_berth_m": float(berth) if isinstance(berth, int | float) else None,
            "productivity.mode": "total", "productivity.value": b.num(DP, f"DB{rp}"), "productivity.unit": unit,
            "tariff_class": cls, "berth_type": "dolphin" if pid == "balongan" else "beton",
            "note": "; ".join(x for x in (note, "Draft maks = kedalaman − 10 % (Data Pendukung!D2:I6)",
                                          "panjang dermaga: SBM (tanpa dermaga)" if berth == "SBM" else None) if x),
        }, {"jarak_nm": ref(DP, f"CN{rd}"), "name": ref(DPEL, f"{col}3"), "max_draft_m": ref(DPEL, f"{col}5") + " × 0,9",
            "max_loa_m": ref(DPEL, f"{col}6"), "longest_berth_m": ref(DPEL, f"{col}8"),
            "productivity": ref(DP, f"DB{rp}") + " (produktivitas per kapal)", "tariff_class": f"{BP} (per pelabuhan)"})

    # Kapal (Data Pendukung X12:AP31)
    ship_id: dict[str, str] = {}
    sfoc = b.num(M, "C285") * 1e6  # ton/kWh → g/kWh
    for r in SHIP_ROWS:
        code = str(b.v(DP, f"Y{r}"))
        form = code.split()[0]
        vmax, vavg = b.v(DP, f"AD{r}"), b.v(DP, f"AE{r}")
        if not isinstance(vavg, int | float):
            continue  # PT 2: VS Max & VS Average kosong (asumsi pt2_speed)
        ship_id[code] = sid(code)
        imo = str(b.v(DP, f"X{r}"))
        loa, lpp = b.num(DP, f"AF{r}"), b.v(DP, f"AG{r}")
        z = b.num(DP, f"Z{r}")
        vals = {
            "id": sid(code), "name": f"{code} (IMO {imo})", "ship_type": SHIP_TYPE[form], "imo": imo, "loa_m": loa,
            "lpp_m": float(lpp) if isinstance(lpp, int | float) and lpp > 0.5 * loa else None,
            "beam_m": b.num(DP, f"AH{r}"), "draft_m": b.num(DP, f"AI{r}"), "speed_kn": float(vavg),
            "ballast_speed_kn": float(vmax) if isinstance(vmax, int | float) else None, "dwt_t": b.num(DP, f"AB{r}"),
            "gt": b.num(DP, f"AC{r}"), "me_kw": b.num(DP, f"AJ{r}"),
            "cargo_capacity_m3": None if form == "PK" else z, "teu_capacity": int(z) if form == "PK" else None,
            "sfoc_me_g_kwh": sfoc, "sfoc_ae_g_kwh": sfoc,
            "note": "; ".join(x for x in (
                f"Opsi {code} (Data Pendukung!Y{r}); nama kapal tidak ada di workbook (hanya IMO)",
                "Vs = VS Average (bermuatan), V ballast = VS Max (Excel: jarak/VS Max + jarak/VS Average)",
                "LPP Data Pendukung!AG20 = 32 m (salah ketik) tidak dipakai" if code == "GC 4" else None,
                "daya ME 20.025 kW = salinan kapasitas ruang muat (AJ17)? dipakai apa adanya, perlu konfirmasi"
                if code == "GC 1" else None) if x),
        }
        refs = {k: ref(DP, f"{c}{r}") for k, c in (("imo", "X"), ("loa_m", "AF"), ("beam_m", "AH"), ("draft_m", "AI"),
                                                     ("speed_kn", "AE"), ("ballast_speed_kn", "AD"), ("dwt_t", "AB"),
                                                     ("gt", "AC"), ("me_kw", "AJ"))}
        refs |= {"sfoc_me_g_kwh": ref(M, "C285") + " ton/kWh × 10⁶", "sfoc_ae_g_kwh": ref(M, "C285") + " ton/kWh × 10⁶",
                 "name": ref(DP, f"Y{r}")}
        if vals["lpp_m"]:
            refs["lpp_m"] = ref(DP, f"AG{r}")
        if form == "PK":
            refs["teu_capacity"] = ref(DP, f"Z{r}") + " (kolom 'Payload (m3)' berisi TEU)"
        else:
            refs["cargo_capacity_m3"] = ref(DP, f"Z{r}")
        add("Kapal", vals, refs)

    # TCH: titik (Range DWT min, tarif) — regresi Excel AX:AY = titik yang sama
    for stype, rows in TCH_ROWS.items():
        labels = TCH_LABELS.get(stype, ())
        for i, r in enumerate(rows):
            add(TCH, {"ship_type": stype, "label": labels[i] if i < len(labels) else None,
                      "size": b.num(DP, f"AU{r}"), "usd_per_day": b.num(DP, f"AW{r}"),
                      "note": f"{DP}!AU{r}, AW{r}"})

    # Alat BM (Data Pendukung BI11:BU16); harga Rp → USD dengan kurs AQ8
    usd = b.num(DP, "AQ8")
    for r in (11, 12, 13):
        name = str(b.v(DP, f"BI{r}"))
        p = b.num(DP, f"BN{r}")
        add("Alat BM", {"id": f"eq.{name.lower().replace(' ', '_')}", "name": name, "kind": "MLA", "terminal_id": "CC",
                        "price_usd": b.num(DP, f"BJ{r}") / usd, "productivity.CC.unload": p, "productivity.CC.load": p,
                        "productivity.CC.unit": "t/h",
                        "note": f"Harga Rp {b.num(DP, f'BJ{r}'):,.0f} ({DP}!BJ{r}) ÷ kurs {DP}!AQ8."},
            {"name": ref(DP, f"BI{r}"), "price_usd": ref(DP, f"BJ{r}"), "productivity": ref(DP, f"BN{r}")})
    for r in (14, 15, 16):
        name = str(b.v(DP, f"BI{r}"))
        gc, pk, ck = b.num(DP, f"BO{r}"), b.num(DP, f"BP{r}"), b.num(DP, f"BQ{r}")
        add("Alat BM", {"id": f"eq.{name.lower().replace(' ', '_')}", "name": name, "kind": "HMC", "terminal_id": "MP",
                        "price_usd": b.num(DP, f"BJ{r}") / usd,
                        "productivity.GC.unload": gc, "productivity.GC.load": gc, "productivity.GC.unit": "t/h",
                        "productivity.PK.unload": pk, "productivity.PK.load": pk, "productivity.PK.unit": "box/h",
                        "productivity.CK.unload": ck, "productivity.CK.load": ck, "productivity.CK.unit": "t/h",
                        "note": f"Harga Rp {b.num(DP, f'BJ{r}'):,.0f} ({DP}!BJ{r}) ÷ kurs {DP}!AQ8; GC t/gang/jam."},
            {"name": ref(DP, f"BI{r}"), "price_usd": ref(DP, f"BJ{r}"),
             "productivity": f"{DP}!BO{r}:BQ{r} (GC t/j, PK box/j, CK t/j)"})

    # Terminal KEK (Data Pendukung EB:EH konstruksi dermaga; Model Hitung Baru DW25/DW32 lebar trestle)
    add("Terminal KEK", {"id": "MP", "alat_rencana": "eq.hmc_3", "max_per_berth": 4, "name": "Dermaga multipurpose",
                         "cargo_forms": ["PK", "GC", "CK"], "berth_unit_length_m": b.num(DP, "EC9"),
                         "berth_width_m": b.num(DP, "EC12"), "equipment_kind": "HMC", "berth_layout": "quay",
                         "trestle_width_m": b.num(M, "DW32"), "berth_price_key": "dermaga_multipurpose"},
        {"berth_unit_length_m": ref(DP, "EC9"), "berth_width_m": ref(DP, "EC12"), "trestle_width_m": ref(M, "DW32"),
         "berth_price_key": f"{M}!E463 = n × {DP}!EC12 × EC9 × EC13 (Rp/m²)",
         "max_per_berth": f"{DP}!BX61:BZ64 (maks 4 per rentang LOA)"})
    add("Terminal KEK", {"id": "CC", "alat_rencana": "eq.mla_3", "max_per_berth": 1, "name": "Jetty curah cair",
                         "cargo_forms": ["CC"], "berth_unit_length_m": b.num(DP, "EC9"),
                         "berth_width_m": b.num(DP, "EC12"), "equipment_kind": "MLA", "berth_layout": "jetty",
                         "trestle_width_m": b.num(M, "DW25"), "berth_price_key": "jetty_curah_cair"},
        {"berth_unit_length_m": ref(DP, "EC9"), "berth_width_m": ref(DP, "EC12"), "trestle_width_m": ref(M, "DW25"),
         "berth_price_key": f"{M}!E464 = n × {DP}!EG9 (Rp/jetty)", "max_per_berth": f"{M}!CU24:CU30 (1 MLA per jetty)"})

    # Batimetri (Model Hitung Baru!EE11:EF29, profil yang dipakai regresi EK25:EK26)
    for r in range(11, 30):
        add("Batimetri", {"distance_m": b.num(M, f"EE{r}"), "depth_m": b.num(M, f"EF{r}")},
            {"distance_m": ref(M, f"EE{r}"), "depth_m": ref(M, f"EF{r}")})

    # Muatan
    for fid, ten, direction, com, form, unit, port, code, _mrow, src in FLOWS:
        vals: dict[str, Any] = {"id": fid, "port_id": port, "kapal_rencana": ship_id[code], "tenant_id": ten,
                                "direction": direction, "commodity_id": com, "cargo_form": form, "unit": unit}
        refs: dict[str, str] = {}
        if isinstance(src, int):
            r = src
            vals |= {"volume.mode": "independent", "volume.start_year": int(b.num(M, f"C{r}")),
                     "volume.initial": b.num(M, f"I{r}"), "volume.maximum": b.num(M, f"J{r}"),
                     "volume.growth_rate": b.num(M, f"L{r}")}
            refs |= {"volume.start_year": ref(M, f"C{r}"), "volume.initial": ref(M, f"I{r}"),
                     "volume.maximum": ref(M, f"J{r}"), "volume.growth_rate": ref(M, f"L{r}")}
        else:
            basis, cell = src
            vals |= {"volume.mode": "ratio", "volume.basis_flow_id": basis, "volume.ratio": b.num(M, cell)}
            refs |= {"volume.ratio": ref(M, cell) + (" (ton kabel / ton bijih; TEU oleh engine dari kemasan)"
                                                     if fid == "out.gerai" else "")}
        add("Muatan", vals, refs)

    # Fase (Kesimpulan (2)!B13:D13: 1-5, 6-10, 11-20)
    for name, s, e in (("pendek", 1, 5), ("menengah", 6, 10), ("panjang", 11, 20)):
        add("Fase", {"name": name, "start_year": s, "end_year": e}, {"name": "Kesimpulan (2)!B13:D13"})

    # Tarif per pelabuhan (Biaya Pelabuhan) → kelas tarif engine
    for vals, refs in tariff_rows(b):
        add(TARIF, vals, refs)
    for vals in tug_rows(b):
        add(TUNDA, vals)

    for a in ASSUMPTIONS:
        add("Asumsi", a)

    # Kasus (jalur → nilai, sel)
    h = 24.0
    kasus: dict[str, tuple[Any, str]] = {
        "meta.id": ("k24-palu", ""), "meta.name": ("K24 — KEK Palu", ""),
        "meta.kek_name": ("KEK Palu", ""), "meta.kek_port_name": ("TERSUS KEK Palu", "Soal!T10 (KEK, kode X)"),
        "meta.location": ("Palu, Sulawesi Tengah", ""),
        "meta.description": ("Tugas Perencanaan Transportasi Laut Kelompok 24 (PRIMO), Teknik Transportasi Laut ITS. "
                             "Uji ketiga v2 (Tahap 12c), masuk lewat template standar.", ""),
        "meta.extracted_at": (dt.date.today().isoformat(), ""),
        "horizon.years": (20, f"{M}!B13"),
        "params.at_hours": ((b.num(M, "C194") + b.num(M, "C224")) * h,
                            f"{M}!C194 AT+WT KEK 0,2 hari + C224 waktu tetap pelabuhan asal/tujuan 0,45 hari (AT+WT+ET+IT+NOT)"),
        "params.wt_hours": (0, f"{M}!C194, C224 (digabung di at_hours)"),
        "params.it_hours": (b.num(M, "C99") * h, f"{M}!C99 IT+NOT 0,25 hari di tambatan KEK"),
        "params.working_days_per_year": (b.num(M, "C181"), f"{M}!C181"),
        "params.commission_days": (b.num(M, "C181"), f"{M}!C181 (jumlah kapal = RTD·F / 365, B254)"),
        "params.bor_max": (b.num(M, "C180"), f"{M}!C180"),
        "params.mcr": (1.0, f"{M}!C284:C285 (tanpa faktor MCR)"),
        "params.fuel_share_me_sea": (b.num(M, "C284"), f"{M}!C284"),
        "params.fuel_share_me_port": (b.num(M, "G284"), f"{M}!G284"),
        "params.fuel_share_ae_sea": (1.0, f"{M}!C302 (AE laut penuh)"),
        "params.fuel_share_ae_port": (1.0, f"{M}!C302 (AE pelabuhan penuh)"),
        "params.ae_me_power_ratio": (b.num(M, "C299"), f"{M}!C299"),
        "params.fuels[MFO].price_rp_per_l": (b.num(M, "C314"), f"{M}!C314"),
        "params.fuels[MFO].density_kg_m3": (b.num(M, "C315") * 1e6, f"{M}!C315 ton/liter"),
        "params.fuels[HSD].price_rp_per_l": (b.num(M, "C329"), f"{M}!C329"),
        "params.fuels[HSD].density_kg_m3": (b.num(M, "C330") * 1e6, f"{M}!C330 ton/liter"),
        "params.me_fuel": ("MFO", f"{M}!B314 (BBM ME = MFO)"),
        "params.ae_fuel": ("HSD", f"{M}!B329 (BBM AE = HSD)"),
        "params.usd_rate": (usd, f"{DP}!AQ8"),
        "params.discount_rate": (b.num(M, "C475"), f"{M}!C475"),
        "params.escalation_infra": (b.num(DP, "EC14"), f"{DP}!EC14 / EG10 / {M}!EA39"),
        "params.escalation_equipment": (b.num(M, "CO55"), f"{M}!CO55"),
        "params.apply_escalation": (True, f"{M}!F439:F440, {DP}!EC19 (harga × (1 + e)^t)"),
        "params.shipping_escalation": (b.num(M, "C476"), f"{M}!C476 'Kenaikan bbm' × seluruh biaya pelayaran (Z477)"),
        "params.escalate_fuel": (True, f"{M}!Z477"),
        "params.escalate_tch": (True, f"{M}!Z477 (keputusan pengguna 2026-11-29: komponen = parameter)"),
        "params.escalate_port": (True, f"{M}!Z477"),
        "params.payload_dwt_ratio": (0.9, f"{M}!DQ7:DQ16 = 90 % DWT"),
        "params.teu_weight_dwt_ratio": (0.9, f"{M}!DQ10, DQ15:DQ16 = ROUNDUP(90 % DWT / t per TEU)"),
        "params.teu_weight_mode": ("per_ship", f"{M}!DQ10, DQ15:DQ16 (TEU per call dibatasi 90 % DWT / berat per TEU)"),
        "params.teu_nominal_weight_t": (20.0, f"{M}!DQ10, DQ15 (90 % DWT / 20 t per TEU)"),
        "params.container.inner_length_m": (b.num(M, "BA33"), f"{M}!BA33"),
        "params.container.inner_width_m": (b.num(M, "BA34"), f"{M}!BA34"),
        "params.container.inner_height_m": (b.num(M, "BA35"), f"{M}!BA35"),
        "kek_site.name": ("TERSUS KEK Palu", ""),
        "kek_site.waterside.depth_rule": ("margin", f"{M}!DV14 clearance 1 m"),
        "kek_site.waterside.depth_margin_m": (b.num(M, "DV14"), f"{M}!DV14"),
        "plans[0].id": ("k24-excel", ""),
        "plans[0].name": ("Rencana K24 (Model Hitung Baru)", f"{M}!CD7:DC16"),
        "plans[0].description": ("Kapal & alat terpilih di sheet Model Hitung Baru K24 (= Kesimpulan (2)!B4:K4). "
                                 "Dihitung ulang dengan engine v2 berbeda karena koreksi audit A49+.", ""),
        "plans[0].waterside_mode": ("trestle", f"{M}!DV10:DW12"),
        "plans[0].staging": ("phase", "Kesimpulan (2)!B13:D13"),
    }
    lanjutan: list[tuple[str, Any, str]] = [
        ("unit_prices[dermaga_multipurpose].unit", "m²", f"{DP}!EC13 Rp/m²"),
        ("unit_prices[dermaga_multipurpose].price_rp", b.num(DP, "EC13"), f"{DP}!EC13"),
        ("unit_prices[jetty_curah_cair].price_rp", b.num(DP, "EG9"), f"{DP}!EG9"),
        ("unit_prices[trestle].price_rp", b.num(M, "EF34"), f"{M}!EF34 (Rp/m²)"),
        ("unit_prices[dredging].price_rp", b.num(M, "EF35"), f"{M}!EF35 (Rp/m³)"),
    ]
    bands = [(0, 150, 1), (150, 225, 2), (225, 400, 3), (400, None, 4)]
    for i, (lo, hi, n) in enumerate(bands):
        lanjutan += [(f"equipment_rules.loa_bands[{i}].loa_min_m", lo, f"{DP}!BX{61 + i}"),
                     (f"equipment_rules.loa_bands[{i}].loa_max_m", hi, f"{DP}!BY{61 + i}"),
                     (f"equipment_rules.loa_bands[{i}].per_berth", n, f"{DP}!BZ{61 + i}")]
    return tables, kasus, lanjutan, pack_refs, ship_id


# ─── tarif per pelabuhan ────────────────────────────────────────────────────────────────────────
#: rentang GT tunda gabungan (batas Amamapare/Ambon, Priok/Balongan, Tokyo)
GT_BANDS = [0, 1500, 3500, 8000, 14000, 15000, 18000, 26000, 40000, 75000]
TUG_HOURS_CELL, TUGS_CELL = "C360", "G360"


def _band(edges: list[tuple[float, float]], gt_min: float) -> float:
    """Nilai rentang Excel (batas atas inklusif) untuk rentang gabungan yang mulai di gt_min."""
    for hi, v in edges:
        if gt_min < hi:
            return v
    return edges[-1][1]


def tariff_rows(b: Book) -> list[tuple[dict, dict]]:
    """Satu kelas tarif per pelabuhan; tarif K24 seluruhnya Rp (termasuk pelabuhan luar negeri) → kolom luar negeri =
    Rp ÷ kurs. Tambat dolphin = beton (satu tarif per pelabuhan). Komponen yang tidak terpetakan dicatat di note."""
    usd = b.num(DP, "AQ8")
    e = lambda c: b.num(BP, c)  # noqa: E731
    spec = {  # kelas: (labuh/GT, pandu tetap, pandu/GT, tambat/GT/etmal, B/M per ton, B/M per TEU, refs, catatan)
        "sgp": (e("E7"), e("E13"), 0.0, e("E9"), e("E21"), None, "E7, E13, E9, E21",
                "Labuh tetap Rp 394.922/kunjungan (E6) tidak terpetakan"),
        "bontang": (e("E28"), e("E41"), e("E42"), e("E47"), e("E45"), None, "E28, E41:E42, E47, E45", None),
        "shanghai": (e("E53"), e("E57"), e("E58"), e("E55"), 0.0, e("E63"), "E53, E57:E58, E55, E63",
                     "Labuh tetap Rp 350.000 (E52) tidak terpetakan; B/M petikemas kosong E64 tidak dikenakan per TEU isi"),
        "amamapare": (e("E69"), e("E72"), e("E73"), e("E70"), e("E81"), None, "E69, E72:E73, E70, E81", None),
        "balongan": (e("E212"), e("I220"), e("I221"), e("E215"), e("E231"), None, "E212, I220:I221, E215 (SBM), E231",
                     None),
        "benoa": (e("E86"), e("E88"), e("E89"), e("E93"), e("E97"), None, "E86, E88:E89, E93, E97",
                  "Kepil Rp 300.000 & alur Rp 30.110/GT (E94:E95) tidak dipakai Excel"),
        "ambon": (e("E100"), e("E103"), e("E104"), e("E101"), e("E112"), None, "E100, E103:E104, E101, E112", None),
        "priok": (e("E118"), e("E134"), e("E135"), e("E125"), 0.0, e("E167"), "E118, E134:E135, E125, E167",
                  "B/M petikemas kosong E168 tidak dikenakan per TEU isi"),
        "tokyo": (0.0, e("E173"), e("I173"), e("E201") + e("E202"), 0.0, e("E204"), "E173, I173, E201:E202, E204",
                  "Labuh per kapal per 12 jam (E181:E197, per rentang GT) tidak terpetakan; tambat ≈ 2–12 jam + 12 jam "
                  "berikutnya per etmal"),
    }
    out = []
    for cls, (labuh, p_fix, p_var, tambat, bm_t, bm_teu, cells, note) in spec.items():
        vals = {"tariff_class": cls, "labuh_domestic_rp_per_gt": labuh, "labuh_foreign_usd_per_gt": labuh / usd,
                "pandu_domestic_fixed_rp": p_fix, "pandu_domestic_var_rp_per_gt": p_var,
                "pandu_foreign_fixed_usd": p_fix / usd, "pandu_foreign_var_usd_per_gt": p_var / usd,
                "tambat_domestic_rp_per_gt_etmal.beton": tambat, "tambat_domestic_rp_per_gt_etmal.dolphin": tambat,
                "tambat_foreign_usd_per_gt_etmal.beton": tambat / usd,
                "tambat_foreign_usd_per_gt_etmal.dolphin": tambat / usd,
                "bm_domestic_rp_per_ton": bm_t, "bm_foreign_rp_per_ton": bm_t,
                "bm_domestic_rp_per_teu": bm_teu, "bm_foreign_rp_per_teu": bm_teu,
                "note": f"{BP}!{cells}; luar negeri = Rp ÷ kurs" + (f"; {note}" if note else "")}
        out.append((vals, {}))
    return out


def tug_rows(b: Book) -> list[dict]:
    """Tunda per gerakan (engine: 2 gerakan per call) = tarif Excel per call ÷ 2. Excel: tarif per jam × 5 jam (C360)
    × 2 kapal tunda (G360) per call, kecuali yang ditandai."""
    usd = b.num(DP, "AQ8")
    hrs, tugs = b.num(M, TUG_HOURS_CELL), b.num(M, TUGS_CELL)
    e = lambda c: b.num(BP, c)  # noqa: E731
    pt = [(3500, e("E218")), (8000, e("E219")), (14000, e("E220")), (18000, e("E221")), (26000, e("E222")),
          (40000, e("E223")), (75000, e("E224")), (1e12, e("E225"))]
    priok = [(3500, e("E142")), (8000, e("E143")), (14000, e("E144")), (18000, e("E145")), (26000, e("E146")),
             (40000, e("E147")), (75000, e("E148")), (1e12, e("E149"))]
    small = [(1500, e("E75")), (8000, e("E76")), (18000, e("E77")), (75000, e("E78")), (1e12, e("E79"))]
    ambon = [(1500, e("E106")), (8000, e("E107")), (18000, e("E108")), (75000, e("E109")), (1e12, e("E110"))]
    tokyo = [(15000, e("E178")), (1e12, e("E177"))]
    rows = []
    for i, lo in enumerate(GT_BANDS):
        hi = GT_BANDS[i + 1] if i + 1 < len(GT_BANDS) else None
        per_call = {  # (tetap Rp per call, variabel Rp/GT per call)
            # Jurong: per rentang LOA (E15:E19); semua kandidat tanker LOA 171–243,8 m → rentang 145–250 m (E17)
            "sgp": (e("E17") * hrs, 0.0),
            # Bontang: (pokok + tambahan·GT) × jam; Excel X32 (kosong) menggantikan E32 (A60)
            "bontang": (e("E32") * hrs, e("E33") * hrs),
            "shanghai": (e("E60") * hrs, e("E61") * tugs * hrs),
            "amamapare": (_band(small, lo) * tugs * hrs, 0.0),
            "balongan": (_band(pt, lo) * hrs * tugs, (e("E227") if lo < 75000 else e("E228")) * hrs * tugs),
            "benoa": (e("E91") * tugs, e("E92") * tugs * hrs),
            "ambon": (_band(ambon, lo) * tugs * hrs, 0.0),
            "priok": (_band(priok, lo) * hrs * tugs, (e("E151") if lo < 75000 else e("E152")) * hrs * tugs),
            "tokyo": ((e("E175") + _band(tokyo, lo)) * hrs, 0.0),
        }
        for cls, (fix, var) in per_call.items():
            rows.append({"tariff_class": cls, "gt_min": float(lo), "gt_max": float(hi) if hi else None,
                         "fixed_domestic_rp": fix / 2, "var_domestic_rp_per_gt": var / 2,
                         "fixed_foreign_usd": fix / 2 / usd, "var_foreign_usd_per_gt": var / 2 / usd})
    return rows


ASSUMPTIONS = [
    {"id": "fixed_times", "topic": "Waktu tetap per call", "status": "dari_excel",
     "text": "K24: AT+WT KEK 0,2 hari (Model Hitung Baru!C194), waktu tetap pelabuhan asal/tujuan 0,45 hari (AT+WT+ET+IT+NOT, "
             "C224), IT+NOT di tambatan KEK 0,25 hari (C99). v2: at_hours = 15,6 j (0,2 + 0,45 hari), it_hours = 6 j "
             "(dipakai juga untuk okupansi tambatan KEK); RTD sama dengan Excel."},
    {"id": "speeds", "topic": "Kecepatan kapal", "status": "dari_excel",
     "text": "Excel: sea time = jarak/VS Max + jarak/VS Average. v2 (keputusan pengguna 2026-11-29): Vs bermuatan = VS "
             "Average, V ballast = VS Max; sea time sama dengan Excel."},
    {"id": "payload_volume", "topic": "Payload terbatas volume", "status": "dari_excel",
     "text": "Payload = kapasitas ruang muat (Data Pendukung!Z, m³) × massa jenis (Model Hitung Baru!DD), dibatasi 0,9·DWT "
             "(keputusan pengguna 2026-11-29, generalisasi `cargo_capacity_m3`). Excel memakai V·ρ selama ≤ DWT penuh (A50)."},
    {"id": "pt2_speed", "topic": "Kapal PT 2 (IMO 9387970)", "status": "perlu_konfirmasi",
     "text": "VS Max & VS Average kosong di Data Pendukung!AD13:AE13 (sea time Excel galat) → tidak dimasukkan sebagai kandidat."},
    {"id": "ship_names", "topic": "Nama kapal", "status": "asumsi",
     "text": "Daftar kapal terpakai (Data Pendukung X12:AP31) hanya berisi kode dan IMO; nama = kode + IMO."},
    {"id": "tariffs", "topic": "Tarif per pelabuhan", "status": "dari_excel",
     "text": "Sheet Biaya Pelabuhan berisi tarif per pelabuhan (10 bentuk berbeda). v2 (keputusan pengguna 2026-11-29): satu "
             "kelas tarif per pelabuhan dipetakan ke struktur engine; komponen tak terpetakan (labuh tetap Jurong & "
             "Shanghai, labuh Tokyo per 12 jam, tunda Jurong per rentang LOA → rentang kandidat 145–250 m) dicatat (A58)."},
    {"id": "escalation", "topic": "Eskalasi biaya pelayaran", "status": "dari_excel",
     "text": "Excel menaikkan seluruh biaya pelayaran 1 %/th (Model Hitung Baru!C476, label 'kenaikan bbm'). v2 "
             "(keputusan pengguna 2026-11-29): parameter shipping_escalation dengan pilihan komponen (BBM, TCH, jasa "
             "pelabuhan); K24 = ketiganya seperti Excel."},
    {"id": "storage", "topic": "Fasilitas darat", "status": "asumsi",
     "text": "Perencanaan Fasilitas Daratan K24 tidak masuk total biaya Excel (Model Hitung Baru!A495:A498 kosong, A57). "
             "v2 menghitung penyimpanan dengan parameter acuan K15."},
    {"id": "acuan_k15", "topic": "Data dari acuan K15", "status": "asumsi",
     "text": "Tidak ada di K24 sehingga diambil dari K15: parameter penyimpanan & alat lapangan, harga satuan selain "
             "dermaga/jetty/trestle/keruk, umur ekonomis, kondisi perairan selain aturan kedalaman, ukuran kontainer "
             "selain dimensi dalam (tara, berat maks)."},
    {"id": "kek_port_charges", "topic": "Jasa kepelabuhanan di KEK", "status": "asumsi",
     "text": "K24 tidak mengenakan tarif di TERSUS (tarif Pelabuhan Pantoloan, Biaya Pelabuhan!C235, tidak dirujuk); "
             "v2 sama (kek_site.port_charges = none)."},
    {"id": "gc1_power", "topic": "Daya ME GC 1", "status": "perlu_konfirmasi",
     "text": "Data Pendukung!AJ17 = 20.025 kW sama dengan kapasitas ruang muat Z17 (kemungkinan salah salin) untuk kapal "
             "13.036 DWT."},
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
        ws.cell(i, 3, f"K24: {cell}")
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
                else:
                    obj.setdefault("refs", {})[k] = cell
    kab = next(c for c in d["commodities"] if c["id"] == "kabel")
    kab["packaging"]["refs"] = pack_refs
    for i, (_, refs) in enumerate(tables.get("Batimetri", [])):
        d["kek_site"]["bathymetry"][i]["refs"] = refs
    plan = d["plans"][0]
    plan["refs"] = {"ship_by_flow": f"{M}!DC7:DC16 (= Kesimpulan (2)!B4:K4)", "MP": f"{M}!CO46 / CP53",
                    "CC": f"{M}!CV46 / CP54", "waterside_mode": f"{M}!DV10:DW12"}
    for path, (_, cell) in kasus.items():
        if cell and not path.startswith("plans"):
            for parent, key, _ in resolve(d, path):
                parent.setdefault("refs", {})[str(key)] = cell
    for path, _, cell in lanjutan:
        for parent, key, _ in resolve(d, path):
            parent.setdefault("refs", {})[str(key)] = cell
    usd_note = f"{BP} (tarif Rp; kolom luar negeri = Rp ÷ {DP}!AQ8)"
    for c in d["tariffs"]["classes"]:
        num = [k for k, v in c.items() if isinstance(v, int | float) and not isinstance(v, bool)]
        c["refs"] = {k: c["note"].split(";")[0] for k in num} | {
            k: usd_note for k in num if "foreign" in k and "usd" in k}
        c["refs"] |= {k: c["note"].split(";")[0] for k in ("tambat_domestic_rp_per_gt_etmal",
                                                            "tambat_foreign_usd_per_gt_etmal")}
        for t in c["tug"]:
            t["refs"] = {k: f"{BP} tunda × {M}!{TUG_HOURS_CELL} jam × {TUGS_CELL} kapal ÷ 2 gerakan" for k in t
                         if k not in ("refs", "note")}
    for g in d["tariffs"]["tug_gt_bands"]:
        g["refs"] = {"gt_min": f"{BP} rentang GT tunda gabungan", "gt_max": f"{BP} rentang GT tunda gabungan"}
    d["kek_site"]["bathymetry_source"] = "peta_navigasi"
    d["meta"]["source_files"] = ["Perencanaan Transportasi Laut Kelompok 24 (2).xlsx", "PRIMO TPT SIDANG-cleand.pdf",
                                 "PRIMO TPT SIDANG.pptx"]
    for t in d["ship_types"]:
        for p in t["tch_points"]:
            if (p.get("note") or "").startswith(DP):
                a, c = p["note"].split(", ")
                p["refs"] = {"size": a, "usd_per_day": f"{DP}!{c}"}
                p["note"] = None
    return Case.model_validate(d)


# ───────────────────────────────────────────────────────────────────────────────────────────────
# angka kunci Excel (pembanding per mata rantai)
# ───────────────────────────────────────────────────────────────────────────────────────────────
#: var: (baris flow pertama Model Hitung Baru, satuan, affected_by); baris berurutan mengikuti FLOWS
GOLDEN = {
    "consumption_days": (57, "hari", ["A50", "A51"]),
    "frequency": (72, "call/th", ["A50", "A51"]),
    "cargo_per_call": (87, "ton|TEU/call", ["A50", "A51"]),
    "sea_time_days": (212, "hari/voyage", []),
    "port_time_ext_days": (227, "hari/call", ["A50", "A51"]),
    "port_time_kek_days": (197, "hari/call", ["A50", "A51", "A52", "A53"]),
    "rtd_days": (242, "hari", ["A50", "A51", "A52", "A53"]),
    "fleet": (257, "unit", ["A50", "A51", "A52", "A53", "A54"]),
    "tch": (272, "Rp/th", ["A49", "A50", "A54", "A55"]),
    "fuel_me": (317, "Rp/th", ["A50", "A56"]),
    "fuel_ae": (332, "Rp/th", ["A50", "A56"]),
    "labuh": (347, "Rp/th", ["A50", "A58"]),
    "tunda": (362, "Rp/th", ["A50", "A58", "A60"]),
    "pandu": (377, "Rp/th", ["A50", "A58"]),
    "tambat": (392, "Rp/th", ["A50", "A58", "A59"]),
    "bm": (407, "Rp/th", ["A50", "A58"]),
}
#: baris berthing KEK per flow (CC 102–105, MP 111–116) → urutan FLOWS
BERTH_ROWS = {"in.indo": 102, "in.okinawa": 103, "out.indo": 104, "out.okinawa": 105, "in.hasta": 111,
              "in.gajah": 112, "in.gerai": 113, "out.hasta": 114, "out.gajah": 115, "out.gerai": 116}


def golden(b: Book, ship_id: dict[str, str]) -> dict:
    flows = [f[0] for f in FLOWS]
    out: dict[str, Any] = {"source": "Perencanaan Transportasi Laut Kelompok 24 (2).xlsx", "sheet": M,
                           "extracted_at": dt.date.today().isoformat(), "flows": flows, "series": {}, "terminal": {},
                           "scalars": {}, "ships": {}}
    out["series"]["demand"] = {"unit": "satuan flow/th", "affected_by": [], "ref": f"{M}!G16:Z34",
                               "values": {f: b.row(M, r) for f, r in zip(flows, DEMAND_ROWS, strict=True)}}
    for var, (r0, unit, aff) in GOLDEN.items():
        out["series"][var] = {"unit": unit, "affected_by": aff, "ref": f"{M}!G{r0}:…",
                              "values": {f: b.row(M, r0 + i) for i, f in enumerate(flows)}}
    out["series"]["berthing_kek_days"] = {"unit": "hari/call", "affected_by": ["A50", "A51", "A52", "A53"],
                                          "ref": f"{M}!G102:Z116",
                                          "values": {f: b.row(M, BERTH_ROWS[f]) for f in flows}}
    out["series"]["shipping_total"] = {"unit": "Rp/th", "affected_by": ["A49", "A50", "A54", "A55", "A56", "A58", "A61"],
                                       "ref": f"{M}!G477:Z477", "values": {"total": b.row(M, 477)}}
    term = {"n_berth.MP": (183, ["A50", "A52", "A53"]), "n_berth.CC": (184, ["A50", "A53"]),
            "bor.MP": (190, ["A50", "A52", "A53"]), "bor.CC": (191, ["A50", "A53"]),
            "n_equip.MP": (423, ["A50", "A52", "A53", "A62"]), "n_equip.CC": (424, [])}
    for k, (r, aff) in term.items():
        out["terminal"][k] = {"values": b.row(M, r), "ref": f"{M}!G{r}:Z{r}", "affected_by": aff}
    scal = {
        "depth_req.CC": ("DV17", ["A63"]), "depth_req.MP": ("DV18", []),
        "trestle_len.CC": ("DV25", ["A63", "A64"]), "trestle_len.MP": ("DV32", ["A64"]),
        "trestle_cost.CC": ("DZ25", ["A63", "A64"]), "trestle_cost.MP": ("DZ32", ["A64"]),
        "pv_shipping": ("E507", ["A49", "A50", "A54", "A55", "A56", "A58", "A61", "A65"]),
        "pv_berth": ("E482", ["A52", "A53", "A65"]), "pv_equipment": ("E487", ["A62", "A65"]),
        "pv_waterside": ("E492", ["A63", "A64", "A65"]), "uc_annuity": ("G503", ["A57", "A65"]),
        "discount_rate": ("C475", []),
    }
    for k, (c, aff) in scal.items():
        out["scalars"][k] = {"value": b.num(M, c), "ref": f"{M}!{c}", "affected_by": aff}
    for code, s in ship_id.items():  # tarif TCH Excel per kapal (USD/hari), payload/kapasitas
        r = next(r for r in SHIP_ROWS if b.v(DP, f"Y{r}") == code)
        out["ships"][s] = {"code": code, "tch_usd_day": b.num(DP, f"AO{r}"), "ref": f"{DP}!AO{r}",
                           "affected_by": ["A55"] if code.startswith("PK") else ["A49"] if code.startswith("DB") else []}
    out["payload_excel"] = {f[0]: b.num(M, f"DQ{20 + i}") for i, f in enumerate(FLOWS)}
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
