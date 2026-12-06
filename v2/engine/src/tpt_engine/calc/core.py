"""Inti voyage (Tahap 14c, SPEC §5.10): satu kapal × satu rute × satu muatan, tanpa `Case` utuh.

Rantai §5.1 (bagian bergantung kapal), §5.2–5.3 dan §5.4 untuk satu voyage: input `VoyageSpec` (kapal, tipe kapal,
komoditas, demand per tahun, rute + pelabuhan, ujung terminal sendiri, parameter, buku tarif) → nilai berkunci id
registry. `run._demand_side` / `run.voyage_chain` / `run.cost_chain` Vesper membentuk `VoyageSpec` dari kasus lalu
memanggil fungsi di sini — satu sumber rumus. `POST /api/voyage` memakai `run_voyage` langsung (fondasi aplikasi
turunan, mis. freight calculator satu voyage, dan modul AI).

Ujung terminal sendiri ditulis `KEK` di rute (konstanta `domain.case.KEK`), pelabuhan lain = id di `ports`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.case import (
    Commodity,
    Equipment,
    ExternalPort,
    GlobalParams,
    NonNeg,
    Route,
    Ship,
    ShipType,
    TariffBook,
    TariffCode,
)
from . import cargo, shipcost, vessel, voyage

Value = float | list[float]
ShipUnit = Literal["ton", "TEU"]
PORT_PARTS = ("labuh", "pandu", "tambat", "tunda", "bm")
VOYAGE_SERIES = ("voyage.freq", "voyage.q", "voyage.t_port_kek", "voyage.t_port_ext", "voyage.t_port",
                 "voyage.t_sea", "voyage.rtd", "voyage.f_max", "voyage.n_ship", "voyage.utilization",
                 "voyage.consumption")
COST_SERIES = ("shipcost.fuel_me_l", "shipcost.fuel_ae_l", "shipcost.fuel_me", "shipcost.fuel_ae", "shipcost.voyage",
               "shipcost.tch", "shipcost.port_call", "shipcost.port", "shipcost.total", "shipcost.unit")


class HomeEnd(BaseModel):
    """Ujung terminal sendiri (Vesper: terminal KEK yang melayani bentuk muatan)."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field("KEK", description="nama untuk teks alasan gugur")
    equipment: Equipment | None = Field(
        None, description="alat B/M terminal (produktivitas per bentuk muatan); wajib untuk rantai pelayaran")
    n_equipment: int = Field(1, ge=1, description="alat per tambatan yang melayani kapal (Vesper: dari rentang LOA, A10)")
    tariff_class: TariffCode | None = Field(
        None, description="kelas tarif jasa kepelabuhanan di terminal; kosong = TERSUS tanpa jasa kepelabuhanan")
    berth_type: Literal["beton", "dolphin"] = Field("beton", description="jenis tambatan untuk tarif tambat")
    max_depth_m: float | None = Field(None, gt=0, description="batas kedalaman rencana; kapal dengan kedalaman perlu > "
                                                              "batas gugur (kosong = tanpa batas)")
    depth_rule: Literal["factor", "margin"] = Field("factor", description="kedalaman perlu = faktor × T atau T + margin")
    depth_factor_of_draft: float = Field(1.5, gt=0)
    depth_margin_m: float = Field(1.0, ge=0)


class VoyageSpec(BaseModel):
    """Satu kapal × satu rute × satu muatan (+ tarif, BBM, TCH). Tahun = indeks `demand` (0 = tahun ke-1)."""

    model_config = ConfigDict(extra="forbid")
    label: str = Field("voyage", description="awalan pesan galat/peringatan (Vesper: id flow)")
    ship: Ship
    ship_type: ShipType | None = Field(None, description="tipe kapal (regresi TCH); wajib untuk biaya")
    commodity: Commodity
    cargo_form: str = Field(description="kode bentuk muatan (CC, CK, PK, GC, …)")
    direction: Literal["inbound", "outbound"] = Field(
        description="inbound = bongkar di terminal sendiri (asal = pelabuhan eksternal); outbound = muat")
    unit: ShipUnit = Field(description="satuan volume demand")
    ship_unit: ShipUnit = Field(description="satuan angkut kapal: TEU untuk bentuk muatan petikemas")
    demand: list[NonNeg] = Field(min_length=1, description="volume per tahun dalam satuan `unit`")
    route: Route = Field(description="leg rute; ujung terminal sendiri = 'KEK'")
    ports: list[ExternalPort] = Field(description="pelabuhan eksternal yang disinggahi rute")
    home: HomeEnd = Field(default_factory=HomeEnd)
    params: GlobalParams | None = Field(None, description="parameter global (wajib; API dapat mengisinya dari base_case)")
    tariffs: TariffBook | None = Field(None, description="buku tarif pelabuhan (wajib untuk biaya)")
    allowed_ship_types: list[str] | None = Field(
        None, description="tipe kapal yang boleh membawa bentuk muatan ini; kosong = tidak dicek")


class VoyageResult(BaseModel):
    label: str
    ship_unit: ShipUnit
    feasible: bool
    reasons: list[str] = Field([], description="alasan gugur kelayakan")
    notes: list[str] = Field([], description="catatan data yang tidak menggugurkan")
    values: dict[str, Value] = Field(description="id variabel registry -> angka atau seri tahunan (indeks 0 = tahun ke-1)")
    port_breakdown: dict[str, list[float]] = Field(
        {}, description="biaya pelabuhan per call per komponen (labuh, pandu, tambat, tunda, bm), Rp/call")
    warnings: list[str] = []


def _params(spec: VoyageSpec) -> GlobalParams:
    if spec.params is None:
        raise voyage.VoyageError(f"{spec.label}: parameter global (params) belum diisi")
    return spec.params


# ─── §5.1 bagian bergantung kapal ──────────────────────────────────────────────────────────────
@dataclass
class DemandSide:
    values: dict[str, Value] = field(default_factory=dict)  # cargo.netmax, box_per_teu, ton_per_teu, demand_unit
    teu_cap: float | None = None  # vessel.teu_cap (berkunci kapal)
    tpt: float | None = None
    d_unit: list[float] | None = None  # None = D satuan kapal tidak bisa dihitung (lihat warnings)
    warnings: list[str] = field(default_factory=list)


def demand_side(label: str, commodity: Commodity, unit: ShipUnit, ship_unit: ShipUnit, ship: Ship | None,
                series: list[float], params: GlobalParams) -> DemandSide:
    """§5.1: NetMax, nBox, tonPerTEU, D dalam satuan kapal (kapal kosong → NetMax payload kontainer saja)."""
    out = DemandSide()
    if ship_unit == "TEU":
        cont = params.container
        if ship is None:
            out.warnings.append(f"{label}: belum ada kapal terpilih; NetMax memakai payload kontainer saja")
            nm = cont.max_net_t
        else:
            cap = vessel.teu_capacity(ship, params)
            out.teu_cap = float(cap)
            nm = cargo.net_max(cont, params, ship.dwt_t, cap)
        if nm <= 0:
            out.warnings.append(f"{label}: NetMax ≤ 0 untuk kapal {ship.id if ship else '-'}; kapal tidak bisa membawa "
                                "muatan per TEU")
        out.values["cargo.netmax"] = nm
        if commodity.packaging is not None:
            out.values["cargo.box_per_teu"] = float(cargo.box_per_teu(cont, commodity.packaging, nm))
        out.tpt = cargo.ton_per_teu(cont, commodity, nm)
        out.values["cargo.ton_per_teu"] = out.tpt
        if unit == "ton" and out.tpt <= 0:
            out.warnings.append(f"{label}: tonPerTEU = 0; D_TEU tidak bisa dihitung")
            return out
    out.d_unit = cargo.demand_unit(series, unit, ship_unit, out.tpt)
    out.values["cargo.demand_unit"] = out.d_unit
    return out


# ─── §5.2 kelayakan ─────────────────────────────────────────────────────────────────────────────
def compatible(spec: VoyageSpec) -> bool:
    return spec.allowed_ship_types is None or spec.ship.ship_type in spec.allowed_ship_types


def feasibility(spec: VoyageSpec) -> vessel.Feasibility:
    p = _params(spec)
    return vessel.check(spec.ship, spec.cargo_form, compatible(spec), vessel.ports_on_route(spec.route, spec.ports),
                        p.berth_loa_min_ratio, spec.home, spec.home.name)


# ─── §5.2–5.3 ───────────────────────────────────────────────────────────────────────────────────
def voyage_values(spec: VoyageSpec, d_unit: list[float], tpt: float | None,
                  feas: vessel.Feasibility | None = None) -> dict[str, Value]:
    """§5.2–5.3 untuk satu voyage: nilai berkunci id registry. Tahun tanpa pelayaran = 0."""
    p = _params(spec)
    ship, home = spec.ship, spec.home
    if home.equipment is None:
        raise voyage.VoyageError(f"{spec.label}: belum ada alat terpilih untuk terminal {home.name}")
    port = voyage.port_of_route(spec.route, {x.id: x for x in spec.ports}, spec.direction, spec.label)
    feas = feas or feasibility(spec)
    pay = vessel.payload(ship, p, spec.ship_unit, spec.commodity.density_t_m3, tpt if spec.unit == "ton" else None)
    vb = vessel.ballast_speed(ship, p)
    r_kek = voyage.kek_rate(home.equipment, spec.cargo_form, spec.direction, spec.ship_unit, tpt, p, spec.label)
    r_ext = voyage.port_rate(port.productivity, spec.ship_unit, tpt, p)
    tfix = voyage.t_fix(p)
    tsea = voyage.t_sea(spec.route, ship.speed_kn, vb)
    neq = home.n_equipment

    s: dict[str, list[float]] = {k: [] for k in VOYAGE_SERIES}
    for d in d_unit:
        f = voyage.freq(d, pay)
        if f == 0:
            for k in VOYAGE_SERIES:
                s[k].append(0.0)
            continue
        q = voyage.cargo_per_call(d, f, pay, p.cargo_per_call_mode)
        tk = voyage.t_port_kek(q, r_kek, neq)
        te = voyage.t_port_ext(q, r_ext)
        rt = voyage.rtd(tsea, voyage.t_port(tk, te), tfix)
        fm = voyage.f_max(p.commission_days, rt)
        ns = voyage.n_ship(f, fm)
        for k, v in (("voyage.freq", f), ("voyage.q", q), ("voyage.t_port_kek", tk), ("voyage.t_port_ext", te),
                     ("voyage.t_port", tk + te), ("voyage.t_sea", tsea), ("voyage.rtd", rt), ("voyage.f_max", fm),
                     ("voyage.n_ship", ns), ("voyage.utilization", voyage.utilization(f, ns, fm)),
                     ("voyage.consumption", voyage.consumption_days(q, d))):
            s[k].append(float(v))
    out: dict[str, Value] = {
        "vessel.payload": pay, "vessel.compatible": 1.0 if compatible(spec) else 0.0,
        "vessel.feasible": 1.0 if feas.ok else 0.0, "vessel.neq": float(neq), "vessel.ballast_speed": vb,
        "voyage.t_fix": tfix,
    }
    out.update(s)
    return out


# ─── §5.4 ───────────────────────────────────────────────────────────────────────────────────────
def cost_values(spec: VoyageSpec, ch: dict[str, Value],
                d_flow: list[float]) -> tuple[dict[str, Value], dict[str, list[float]]]:
    """§5.4 dari hasil `voyage_values` (`ch`): nilai berkunci id registry + biaya pelabuhan per call per komponen.
    `d_flow` = demand satuan volume (A7)."""
    p = _params(spec)
    ship, home = spec.ship, spec.home
    if spec.ship_type is None:
        raise shipcost.CostError(f"tipe kapal {ship.ship_type} belum diisi (ship_type)")
    if spec.tariffs is None:
        raise shipcost.CostError("buku tarif pelabuhan (tariffs) belum diisi")
    ae = shipcost.ae_kw(ship, p)
    s_me, s_ae = shipcost.sfoc(ship, p)
    f_me, f_ae = shipcost.fuel_of(p, p.me_fuel), shipcost.fuel_of(p, p.ae_fuel)
    stype = spec.ship_type
    size = float(vessel.teu_capacity(ship, p)) if stype.size_basis == "teu" else ship.dwt_t
    rate = shipcost.tch_rate(stype, size)
    port = voyage.port_of_route(spec.route, {x.id: x for x in spec.ports}, spec.direction, spec.label)
    book = spec.tariffs

    s: dict[str, list[float]] = {k: [] for k in COST_SERIES}
    parts: dict[str, list[float]] = {k: [] for k in PORT_PARTS}

    def col(k: str) -> list[float]:
        v = ch[k]
        assert isinstance(v, list)
        return v

    freq, q, tk, te, tsea, ns = (col(k) for k in ("voyage.freq", "voyage.q", "voyage.t_port_kek", "voyage.t_port_ext",
                                                    "voyage.t_sea", "voyage.n_ship"))
    tfix = ch["voyage.t_fix"]
    assert isinstance(tfix, float)
    for y, f in enumerate(freq):
        if f == 0:
            for k in COST_SERIES:
                s[k].append(0.0)
            for k in PORT_PARTS:
                parts[k].append(0.0)
            continue
        t_call = tk[y] + te[y] + tfix
        me_l = shipcost.fuel_litres(ship.me_kw, s_me, p.mcr, tsea[y], t_call, p.fuel_share_me_sea, p.fuel_share_me_port,
                                    f, f_me.density_kg_m3)
        ae_l = shipcost.fuel_litres(ae, s_ae, p.mcr, tsea[y], t_call, p.fuel_share_ae_sea, p.fuel_share_ae_port, f,
                                    f_ae.density_kg_m3)
        esc = shipcost.escalation(p.shipping_escalation, y)
        me_rp, ae_rp = shipcost.fuel_cost(me_l, f_me), shipcost.fuel_cost(ae_l, f_ae)
        if p.escalate_fuel:
            me_rp, ae_rp = me_rp * esc, ae_rp * esc
        tch = shipcost.tch_cost(rate, p.usd_rate, p.commission_days, ns[y]) * (esc if p.escalate_tch else 1.0)
        call = shipcost.ext_port_call(book, port, ship.gt, te[y], q[y], spec.ship_unit, p.usd_rate)
        if home.tariff_class:
            k_call = shipcost.port_call_cost(book, home.tariff_class, False, home.berth_type, ship.gt, tk[y], q[y],
                                             spec.ship_unit, p.usd_rate)
            for k in PORT_PARTS:
                setattr(call, k, getattr(call, k) + getattr(k_call, k))
        if p.escalate_port and esc != 1.0:
            for k in PORT_PARTS:
                setattr(call, k, getattr(call, k) * esc)
        port_yr = call.total * f
        total = me_rp + ae_rp + tch + port_yr
        for k, v in (("shipcost.fuel_me_l", me_l), ("shipcost.fuel_ae_l", ae_l), ("shipcost.fuel_me", me_rp),
                     ("shipcost.fuel_ae", ae_rp), ("shipcost.voyage", me_rp + ae_rp), ("shipcost.tch", tch),
                     ("shipcost.port_call", call.total), ("shipcost.port", port_yr), ("shipcost.total", total),
                     ("shipcost.unit", shipcost.unit_cost(total, d_flow[y]))):
            s[k].append(float(v))
        for k in PORT_PARTS:
            parts[k].append(float(getattr(call, k)))
    out: dict[str, Value] = {"vessel.ae_kw": ae, "vessel.sfoc_me": s_me, "vessel.sfoc_ae": s_ae, "shipcost.tch_rate": rate}
    out.update(s)
    return out, parts


# ─── satu voyage utuh ───────────────────────────────────────────────────────────────────────────
def run_voyage(spec: VoyageSpec) -> VoyageResult:
    """§5.1–5.4 untuk satu voyage. Galat data → `VoyageError` / `CostError` (pesan berawalan `label`)."""
    p = _params(spec)
    ds = demand_side(spec.label, spec.commodity, spec.unit, spec.ship_unit, spec.ship, list(spec.demand), p)
    if ds.d_unit is None:
        raise voyage.VoyageError("; ".join(ds.warnings) or f"{spec.label}: D satuan kapal tidak bisa dihitung")
    feas = feasibility(spec)
    values: dict[str, Value] = dict(ds.values)
    if ds.teu_cap is not None:
        values["vessel.teu_cap"] = ds.teu_cap
    ch = voyage_values(spec, ds.d_unit, ds.tpt, feas)
    try:
        costs, parts = cost_values(spec, ch, list(spec.demand))
    except shipcost.CostError as e:
        raise shipcost.CostError(f"{spec.label}: {e}") from e
    values.update(ch)
    values.update(costs)
    return VoyageResult(label=spec.label, ship_unit=spec.ship_unit, feasible=feas.ok, reasons=feas.reasons,
                        notes=feas.notes, values=values, port_breakdown=parts, warnings=ds.warnings)
