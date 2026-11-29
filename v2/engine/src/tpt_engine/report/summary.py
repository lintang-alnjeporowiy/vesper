"""Rangkuman ala sheet `Rangkuman` K15 (Tahap 11, SPEC §8 layar 11, §9.5).

Keputusan pengguna (2026-11-29): susunan blok mengikuti sheet `Rangkuman` (tambatan, throughput, lapangan &
penyimpanan, armada, ...) dengan isi dari engine, bukan tiruan tata letak sel (A34: blok investasi sheet itu rusak).
Kolom = fase kasus (`horizon.phases`, K15 Pendek / Menengah / Panjang). Nilai fase = nilai tahun terakhir fase untuk
besaran keadaan (tambatan, kapal, luas, throughput), jumlah dalam fase untuk arus biaya & investasi (kolom fase
pertama memuat juga tahun bangun sebelum tahun operasi 1). Tidak ada rumus baru: setiap baris menunjuk satu variabel
registry (`var`, `key`) agar bisa ditelusuri di laci jejak.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from ..calc import run
from ..domain.case import Assumption, Case
from ..registry import AUDIT, REGISTRY
from ..scenario.compare import Kpi, ScenarioResponse, kpi_of
from ..scenario.sensitivity import SensResponse

REG = {v.id: v for v in REGISTRY}
Agg = Literal["end", "sum", "value", "text"]
MODE_LABEL = {"trestle": "trestle penuh", "mixed": "trestle + keruk", "dredge": "keruk penuh"}
DIRECTION = {"inbound": "in", "outbound": "out"}


class PhaseCol(BaseModel):
    name: str
    start_year: int
    end_year: int


class SumRow(BaseModel):
    label: str
    unit: str = ""
    var: str | None = Field(None, description="id variabel registry (jejak)")
    key: str | None = Field(None, description="kunci konteks hasil engine (flow, terminal, ...)")
    agg: Agg = Field(description="end = nilai tahun terakhir fase; sum = Σ dalam fase; value = skalar; text = teks")
    values: list[float | str | None] = Field(description="satu nilai per fase")
    total: float | str | None = Field(None, description="Σ horizon (sum) atau nilai tunggal (value)")
    audit: list[str] = Field([], description="temuan audit Excel yang menggeser angka ini (A1–A34)")
    group: str | None = Field(None, description="kelompok baris (flow, terminal, jenis) — subjudul / baris pivot")
    item: str | None = Field(None, description="label pendek di dalam kelompok — kolom pivot")


class SumBlock(BaseModel):
    id: str
    title: str
    rows: list[SumRow]
    note: str | None = None
    pivot: bool = Field(False, description="ringkas: satu baris per kelompok, kolom per item (cetak)")


class AuditItem(BaseModel):
    id: str
    text: str
    vars: list[str] = Field(description="variabel rangkuman yang terdampak")


class Summary(BaseModel):
    case_id: str
    case_name: str
    location: str | None = None
    generated: str = Field(description="tanggal dibuat (ISO)")
    plan_id: str | None = None
    plan_name: str | None = None
    phases: list[PhaseCol]
    blocks: list[SumBlock]
    kpi: Kpi
    audit: list[AuditItem]
    assumptions: list[Assumption]
    scenarios: ScenarioResponse | None = Field(None, description="hasil layar 11 terakhir (bila dikirim)")
    sensitivity: SensResponse | None = Field(None, description="tornado layar 11 terakhir (bila dikirim)")
    warnings: list[str] = []


class Context:
    def __init__(self, case: Case, res: run.CalcResult):
        self.case, self.res = case, res
        self.phases = case.horizon.phases or []
        self.tenants = case.by_id("tenants")
        self.comms = case.by_id("commodities")
        self.names: dict[str, str] = {}
        for coll in (case.ships, case.equipment, case.storage.yard_equipment, case.kek_site.terminals):
            self.names.update({x.id: x.name for x in coll})
        for f in case.flows:
            self.names[f.id] = self.flow_label(f.id)
        self.names.update({"total": "total", "site": "tapak", "cy": "CY", "gc": "gudang/lapangan GC", "bulk": "silo",
                           "liquid": "tangki"})

    def flow_label(self, fid: str) -> str:
        f = next(x for x in self.case.flows if x.id == fid)
        t, c = self.tenants.get(f.tenant_id), self.comms.get(f.commodity_id)
        return f"{t.name if t else f.tenant_id} · {DIRECTION[f.direction]} · {c.name if c else f.commodity_id}"

    def label(self, key: str) -> str:
        return self.names.get(key, key)

    def offset(self, var: str) -> int:
        """Tahun yang diwakili indeks 0 seri (investasi: tahun bangun pertama)."""
        return self.res.invest_start_year if var.startswith("invest.") else 1

    def row(self, label: str, var: str, key: str, agg: Agg, unit: str | None = None) -> SumRow | None:
        v = self.res.values.get(var, {}).get(key)
        if v is None:
            return None
        d = REG.get(var)
        u = unit if unit is not None else (d.unit if d else "")
        if not isinstance(v, list):
            return SumRow(label=label, unit=u, var=var, key=key, agg="value", values=[None] * len(self.phases),
                          total=v, audit=list(d.audit) if d else [])
        if agg == "sum":
            u = u.replace("/th", "")  # Σ dalam fase: Rp/th → Rp
        off = self.offset(var)
        out: list[float | str | None] = []
        for i, p in enumerate(self.phases):
            lo = off if (agg == "sum" and i == 0) else p.start_year
            idx = [y - off for y in range(lo, p.end_year + 1) if 0 <= y - off < len(v)]
            if not idx:
                out.append(None)
            elif agg == "sum":
                out.append(sum(v[j] for j in idx))
            else:
                out.append(v[idx[-1]])
        total = sum(v) if agg == "sum" else v[-1]
        return SumRow(label=label, unit=u, var=var, key=key, agg=agg, values=out, total=total,
                      audit=list(d.audit) if d else [])

    def text(self, label: str, values: list[str], var: str | None = None, key: str | None = None) -> SumRow:
        return SumRow(label=label, var=var, key=key, agg="text", values=list(values),
                      total=values[-1] if values and len(set(values)) == 1 else None)

    def unit_of(self, fid: str, unit: str) -> str:
        """Satuan 't | TEU' → satuan flow."""
        u = self.res.units.get(fid)
        return unit.replace("t | TEU", "t" if u == "ton" else "TEU").replace("Rp/t | Rp/TEU",
                                                                            "Rp/t" if u == "ton" else "Rp/TEU")


def _keep(rows: list[SumRow | None]) -> list[SumRow]:
    return [r for r in rows if r is not None]


def _grp(group: str, items: list[tuple[str, SumRow | None]]) -> list[SumRow | None]:
    """Beri kelompok & label pendek pada baris (label lengkap tetap untuk Excel)."""
    for item, r in items:
        if r is not None:
            r.group, r.item = group, item
    return [r for _, r in items]


def build_summary(case: Case, res: run.CalcResult, *, scenarios: ScenarioResponse | None = None,
                  sensitivity: SensResponse | None = None) -> Summary:
    """`rpt.summary` — blok rangkuman per fase dari hasil `calculate()` lengkap."""
    x = Context(case, res)
    plan = next((p for p in case.plans if p.id == res.plan_id), None)
    n = len(x.phases)
    terms = case.kek_site.terminals
    flows = [f.id for f in case.flows]
    blocks: list[SumBlock] = []

    # identitas & rencana
    ships_txt = {}
    for f in flows:
        if f in res.ship_by_flow_phase:
            ships_txt[f] = [x.label(s) for s in res.ship_by_flow_phase[f]]
        else:
            ships_txt[f] = [x.label(res.ship_by_flow.get(f, "–"))] * n
    mode = plan.waterside_mode if plan else "trestle"
    blocks.append(SumBlock(id="identitas", title="Identitas kasus & rencana", rows=[
        x.text("Kasus", [case.meta.name] * n),
        x.text("Kawasan / pelabuhan", [f"{case.meta.kek_name} · {case.meta.kek_port_name}"] * n),
        x.text("Tahun dalam fase", [f"th {p.start_year}–{p.end_year}" for p in x.phases]),
        x.text("Rencana", [plan.name if plan else "–"] * n),
        x.text("Mode perairan", [MODE_LABEL.get(mode, mode)] * n, var="dv.waterside"),
        *[x.text(f"Alat B/M {t.name}", [x.label(res.equipment_by_terminal.get(t.id, "–"))] * n, var="dv.equip",
                 key=t.id) for t in terms],
    ]))

    # tambatan & alat (Rangkuman B1:F23)
    rows: list[SumRow | None] = []
    for t in terms:
        rows += _grp(t.name, [("Tambatan", x.row(f"Jumlah tambatan {t.name}", "terminal.n_berth", t.id, "end")),
                              ("Panjang dermaga", x.row(f"Panjang dermaga {t.name}", "terminal.berth_length", t.id,
                                                        "end")),
                              ("BOR", x.row(f"BOR realisasi {t.name}", "terminal.bor", t.id, "end")),
                              ("Alat B/M", x.row(f"Jumlah alat B/M {t.name}", "terminal.n_equip", t.id, "end"))])
    blocks.append(SumBlock(id="tambatan", title="Tambatan & alat bongkar muat", rows=_keep(rows), pivot=True,
                           note=f"BOR maks {case.params.bor_max:g}; nilai tahun terakhir fase."))

    # throughput per flow (Rangkuman B4:E6, B18:E18, I3, P4)
    rows = [x.row(x.label(f), "cargo.demand_unit", f, "end", x.unit_of(f, "t | TEU")) for f in flows]
    blocks.append(SumBlock(id="throughput", title="Arus bongkar muat per tahun", rows=_keep(rows)))

    # lapangan & penyimpanan (Rangkuman I1:M27, P1:AA35, DW17:DZ19)
    rows = []
    for var in ("storage.cy", "storage.cy_slots", "storage.gc", "storage.bulk_area", "storage.silos",
                "storage.tanks", "storage.pipeline", "storage.yard_equipment", "storage.trucks"):
        d = REG[var]
        for k in res.values.get(var, {}):
            rows += _grp(d.label, [(x.label(k), x.row(f"{d.label} · {x.label(k)}", var, k, "end"))])
    blocks.append(SumBlock(id="penyimpanan", title="Lapangan penumpukan & penyimpanan", rows=_keep(rows)))

    # armada per flow (Rangkuman CL13:CV34)
    rows = []
    for f in flows:
        lab = x.label(f)
        dv = "dv.ship_phase" if f in res.ship_by_flow_phase else "dv.ship"
        rows += _grp(lab, [("Kapal", x.text(f"Kapal · {lab}", ships_txt[f], var=dv, key=f)),
                           ("Frekuensi", x.row(f"Frekuensi · {lab}", "voyage.freq", f, "end")),
                           ("Jumlah kapal", x.row(f"Jumlah kapal · {lab}", "voyage.n_ship", f, "end")),
                           ("RTD", x.row(f"RTD · {lab}", "voyage.rtd", f, "end")),
                           ("Utilisasi", x.row(f"Utilisasi · {lab}", "voyage.utilization", f, "end"))])
    blocks.append(SumBlock(id="armada", title="Armada per flow", rows=_keep(rows), pivot=True))

    # biaya pelayaran
    rows = []
    for f in flows:
        rows += _grp(x.label(f), [
            ("Biaya", x.row(f"Biaya pelayaran · {x.label(f)}", "shipcost.total", f, "sum")),
            ("Per satuan", x.row(f"Biaya pelayaran per satuan · {x.label(f)}", "shipcost.unit", f, "end",
                                 x.unit_of(f, "Rp/t | Rp/TEU")))])
    blocks.append(SumBlock(id="pelayaran", title="Biaya pelayaran", rows=_keep(rows), pivot=True,
                           note="Biaya per fase = Σ nominal dalam fase; per satuan = tahun terakhir fase."))

    # perairan
    rows = []
    for t in terms:
        rows += _grp(t.name, [("Kedalaman perlu", x.row(f"Kedalaman perlu {t.name}", "waterside.depth_req", t.id,
                                                        "end")),
                              ("Trestle", x.row(f"Panjang trestle {t.name}", "waterside.trestle_len", t.id, "end")),
                              ("Volume keruk", x.row(f"Volume keruk {t.name}", "waterside.dredge_vol", t.id, "end"))])
    rows += _grp("Tapak (alur & kolam)", [("Lebar alur", x.row("Lebar alur", "waterside.channel_width", "site", "end")),
                                          ("Kolam putar", x.row("Diameter kolam putar", "waterside.turning_basin",
                                                                "site", "end"))])
    blocks.append(SumBlock(id="perairan", title=f"Fasilitas perairan · {MODE_LABEL.get(mode, mode)}",
                           rows=_keep(rows)))

    # investasi (pengganti blok Rangkuman DW2:EE24 yang rusak, A34)
    rows = []
    for var in ("invest.berth", "invest.handling", "invest.waterside", "invest.storage", "invest.pipeline",
                "invest.yard_equipment"):
        d = REG[var]
        for k in res.values.get(var, {}):
            rows += _grp(d.label, [(x.label(k), x.row(f"{d.label} · {x.label(k)}", var, k, "sum"))])
    rows.append(x.row("Investasi total", "invest.total", "total", "sum"))
    blocks.append(SumBlock(id="investasi", title="Jadwal investasi (nominal)", rows=_keep(rows),
                           note=f"Fase pertama memuat tahun bangun sejak th {res.invest_start_year}. Sheet Rangkuman "
                                "Excel tidak dipakai untuk investasi (A34)."))

    # biaya total & objektif
    rows = [x.row("Total cost", "agg.tc", "total", "sum"),
            x.row("Beban modal", "agg.capital", "total", "sum"),
            x.row("O&M", "agg.om", "total", "sum"),
            x.row("Kapasitas menganggur", "agg.idle", "total", "sum"),
            x.row("NPV biaya total", "obj.npv", "total", "value")]
    for g in run.UNIT_GROUPS:
        u = "Rp/t" if g == "ton" else "Rp/TEU"
        rows += [x.row(f"Anuitas {u}", "agg.annuity", g, "value", u), x.row(f"Levelized {u}", "agg.lcu", g, "value", u)]
    blocks.append(SumBlock(id="biaya", title="Biaya total & objektif", rows=_keep(rows)))

    used: dict[str, list[str]] = {}
    for b in blocks:
        for r in b.rows:
            for a in r.audit:
                if r.var and r.var not in used.setdefault(a, []):
                    used[a].append(r.var)
    for a in REG["rpt.summary"].audit:  # A34: rangkuman disusun dari engine, bukan dari sheet Rangkuman
        used.setdefault(a, []).append("rpt.summary")
    audit = [AuditItem(id=a, text=AUDIT[a], vars=used[a]) for a in AUDIT if a in used]
    return Summary(case_id=case.meta.id, case_name=case.meta.name, location=case.meta.location,
                   generated=date.today().isoformat(), plan_id=res.plan_id, plan_name=plan.name if plan else None,
                   phases=[PhaseCol(name=p.name, start_year=p.start_year, end_year=p.end_year) for p in x.phases],
                   blocks=blocks, kpi=kpi_of(res), audit=audit, assumptions=case.assumptions, scenarios=scenarios,
                   sensitivity=sensitivity, warnings=res.warnings)
