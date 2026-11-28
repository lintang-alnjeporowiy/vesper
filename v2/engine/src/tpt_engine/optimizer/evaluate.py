"""§6.2 — evaluator terdekomposisi (Tahap 9a): NPV dari koefisien kandidat + suku terkopel per komponen terminal.

    NPV = Σ_f opt.pv_ship[f, k_f, e_τ(f)] + Σ_komponen Σ_item Σ_b I_b · (κ_modal[umur, b] + κ_O&M[jenis, b])

- `opt.pv_ship` = PV biaya pelayaran kandidat (separabel per flow, `candidates.py`).
- Suku terkopel = investasi per item & tahun bangun dari kapal/alat terpilih semua flow komponen: tambatan
  ⌈Σ berth-days / (BOR · WD)⌉ tidak pernah turun, alat = tambatan × maks nEq kapal aktif, kapal penentu (maks LOA/B/T)
  → kedalaman → trestle/keruk opsi mode, truk (alat aktif, jarak = trestle), pipa (trestle + LOA × jetty), total
  penyimpanan & alat lapangan (Σ flow, tidak pernah turun), staging plan acuan. Dihitung dengan fungsi `calc.run` yang
  sama dengan `calculate()` (terminal, storage, waterside, truk, pipa, invest) atas kandidat terpilih saja.
- `opt.capital_coef` κ_modal = PV beban modal per rupiah investasi tahun bangun b; `opt.om_coef` κ_O&M = PV O&M per
  rupiah. Objektif linear terhadap investasi per tahun bangun (masukan ROADMAP Tahap 9 butir 4) — bentuk ini dipakai
  MILP Tahap 9b.
- **Komponen** = himpunan terminal yang berbagi fasilitas penyimpanan atau alat lapangan (K15: {MP}, {CC}); antar
  komponen hanya terkopel lewat mode perairan (satu per plan), sehingga untuk mode tetap NPV terpisah per komponen.
  Kapal penentu `site` (alur, kolam putar) hanya dimensi tanpa biaya (keputusan 8a).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from ..calc import agg, run, storage
from ..calc.run import Value
from ..domain.case import Case, Plan, Ship
from .candidates import Candidate, CandidateSet, storage_facility

Mode = Literal["trestle", "mixed", "dredge"]
#: kategori beban modal (= kunci `agg.capital` selain total)
CATEGORIES: tuple[str, ...] = ("berth", "handling", "waterside", "storage", "pipeline", "yard_equipment")


@dataclass(frozen=True)
class Selection:
    """Satu titik ruang keputusan: kapal per flow, alat per terminal, mode perairan."""

    ship_by_flow: dict[str, str]
    equipment_by_terminal: dict[str, str]
    waterside_mode: Mode
    ship_by_flow_phase: dict[str, list[str]] = field(default_factory=dict)  # opsi kapal per fase (Tahap 9b)


#: pilihan satu flow: satu kandidat untuk seluruh horizon, atau kandidat per tahap horizon.phases
Choice = Candidate | Sequence[Candidate]


def _parts(cs: CandidateSet, choice: Choice) -> tuple[list[Candidate], list[int]]:
    """Kandidat distinct dan indeksnya per tahun."""
    n = cs.case.horizon.years
    if isinstance(choice, Candidate):
        return [choice], [0] * n
    distinct = list({c.key: c for c in choice}.values())
    keys = [c.key for c in distinct]
    return distinct, [keys.index(choice[p].key) for p in run.phase_of_year(cs.case)]


def flow_chain(cs: CandidateSet, choice: Choice) -> tuple[list[Ship], dict[str, Value], list[float]]:
    """Kapal per tahun, rantai §5.1–5.4 tersambung per tahun (= calculate), dan D satuan kapal per tahun."""
    distinct, idx = _parts(cs, choice)
    if len(distinct) == 1:
        c = distinct[0]
        return [c.ship] * len(idx), c.chain, c.d_unit
    chain = run.splice([c.chain for c in distinct], idx)
    return [distinct[i].ship for i in idx], chain, [distinct[i].d_unit[y] for y, i in enumerate(idx)]


def pv_ship_of(cs: CandidateSet, choice: Choice) -> float:
    """`opt.pv_ship` pilihan flow: PV biaya pelayaran kandidat tiap tahun."""
    distinct, idx = _parts(cs, choice)
    if len(distinct) == 1:
        return distinct[0].pv_ship
    r = cs.case.params.discount_rate
    return sum(distinct[i].series("shipcost.total")[y] / (1.0 + r) ** (y + 1) for y, i in enumerate(idx))


def first(choice: Choice) -> Candidate:
    return choice if isinstance(choice, Candidate) else choice[0]


def pv_factor(rate: float, start: int, years: int) -> float:
    """Σ_{t = max(1, start)}^{T} (1 + r)^−t."""
    return sum((1.0 + rate) ** -t for t in range(max(1, start), years + 1))


def capital_coef(rate: float, lead: int, life: int, years: int, build_year: int) -> float:
    """`opt.capital_coef` — PV ke th 0 beban modal per rupiah investasi tahun bangun b:
    (1 + r)^(L − 1) · CRF(r, umur) · Σ_{t = b + L}^{T} (1 + r)^−t (sama dengan `agg.capital_charge` lalu `agg.npv`)."""
    return (1.0 + rate) ** (lead - 1) * agg.crf(rate, life) * pv_factor(rate, build_year + lead, years)


def om_coef(rate: float, lead: int, om_rate: float, years: int, build_year: int) -> float:
    """`opt.om_coef` — PV ke th 0 O&M per rupiah investasi tahun bangun b: porsi O&M · Σ_{t = b + L}^{T} (1 + r)^−t."""
    return om_rate * pv_factor(rate, build_year + lead, years)


def asset_coef(case: Case, asset: agg.Asset, build_year: int) -> float:
    """κ_modal + κ_O&M untuk satu item investasi (umur & jenis O&M item itu)."""
    p, h = case.params, case.horizon
    om = p.om_rate_infra if asset.om == "infra" else p.om_rate_equipment
    return (capital_coef(p.discount_rate, h.construction_lead_years, getattr(p.economic_life, asset.life), h.years,
                         build_year)
            + om_coef(p.discount_rate, h.construction_lead_years, om, h.years, build_year))


def components(case: Case) -> list[tuple[str, ...]]:
    """Komponen terminal yang terkopel lewat fasilitas penyimpanan / alat lapangan bersama (urut kasus)."""
    terms = [t.id for t in case.kek_site.terminals]
    parent = {t: t for t in terms}

    def find(t: str) -> str:
        while parent[t] != t:
            t = parent[t]
        return t

    owner: dict[str, str] = {}
    for t in case.kek_site.terminals:
        for form in t.cargo_forms:
            for key in (f"fac:{storage_facility(case, form)}", f"form:{form}"):
                if key in owner:
                    parent[find(t.id)] = find(owner[key])
                else:
                    owner[key] = t.id
    groups: dict[str, list[str]] = {}
    for t in terms:
        groups.setdefault(find(t), []).append(t)
    return [tuple(g) for g in groups.values()]


@dataclass
class ComponentEval:
    """Suku terkopel satu komponen terminal untuk kandidat terpilih."""

    terminals: tuple[str, ...]
    feasible: bool
    reasons: list[str]
    pv: float  # Σ item Σ_b I_b · (κ_modal + κ_O&M)
    pv_by_category: dict[str, float]
    assets: list[agg.Asset]
    values: dict[str, dict[str, Value]]  # nilai terkopel (terminal.n_berth, waterside.*, storage total, invest.*)
    warnings: list[str] = field(default_factory=list)


def _plan(cs: CandidateSet, mode: str) -> Plan:
    base = cs.plan
    if base is None:
        return Plan(id="opt", name="optimizer", ship_by_flow={}, equipment_by_terminal={}, waterside_mode=mode)  # type: ignore[arg-type]
    return base.model_copy(update={"waterside_mode": mode})


def evaluate_component(cs: CandidateSet, terminals: tuple[str, ...], chosen: Mapping[str, Choice],
                       equipment_by_terminal: dict[str, str], mode: str) -> ComponentEval:
    """Suku terkopel komponen dari kandidat terpilih (`chosen`: flow → kandidat atau kandidat per fase; boleh sebagian
    flow komponen — dipakai batas bawah enumerasi). Tidak layak bila mode perairan tidak layak di terminal komponen."""
    case = cs.case
    warns: list[str] = []
    fc = {f: flow_chain(cs, c) for f, c in chosen.items()}
    chains: run.Chains = {f: (ships, ch) for f, (ships, ch, _) in fc.items()}
    plan = _plan(cs, mode)
    values: dict[str, dict[str, Value]] = run.terminal_chain(case, chains)
    values.update(run.storage_chain(case, {f: d for f, (_, _, d) in fc.items()}, chains, warns))
    w_vals, opts, _, _ = run.waterside_chain(case, chains, values, plan, warns)
    values.update(w_vals)
    values["storage.trucks"] = run.truck_chain(case, chains, values, w_vals["waterside.trestle_len"],
                                               equipment_by_terminal, warns)
    values["storage.pipeline"] = run.pipeline_chain(case, chains, values, w_vals["waterside.trestle_len"])
    ip = run.invest_chain(case, values, plan, opts, equipment_by_terminal, warns)
    values.update(ip.values)
    reasons: list[str] = []
    sel = next(o for o in opts if o.selected)
    if not sel.feasible:
        reasons += [x for x in sel.reasons if x.split(":")[0] in terminals]
    reasons += [x for x in warns if "tidak bisa dihitung" in x and x.split(":")[0] in terminals]
    pv_cat: dict[str, float] = {}
    total = 0.0
    for a in ip.assets:
        v = sum(inv * asset_coef(case, a, b) for b, inv in a.cost.items())
        cat = a.var.removeprefix("invest.")
        pv_cat[cat] = pv_cat.get(cat, 0.0) + v
        total += v
    return ComponentEval(terminals, not reasons, reasons, total, pv_cat, ip.assets, values, warns)


@dataclass
class Evaluation:
    """Hasil evaluator: NPV terdekomposisi dan seri yang dicek terhadap `calculate(..., ["agg"])`."""

    selection: Selection
    feasible: bool
    reasons: list[str]
    npv: float  # `opt.npv` = Σ pv_ship + Σ komponen pv (= obj.npv)
    pv_ship: dict[str, float]
    parts: list[ComponentEval]
    tc: list[float]  # = agg.tc
    capital: dict[str, list[float]]  # kategori + total, = agg.capital
    om: dict[str, list[float]]  # kategori + total, = agg.om

    @property
    def pv_coupled(self) -> float:
        return sum(p.pv for p in self.parts)


def chosen_candidates(cs: CandidateSet, sel: Selection) -> tuple[dict[str, Choice], list[str]]:
    """Kandidat per flow (atau per fase) untuk satu pilihan; alasan bila ada flow tanpa kandidat (kapal/alat dibuang
    atau kosong)."""
    out: dict[str, Choice] = {}
    reasons: list[str] = []
    for f in cs.flows:
        eid = sel.equipment_by_terminal.get(cs.terminal_of(f))
        sids = sel.ship_by_flow_phase.get(f) or [sel.ship_by_flow.get(f)]
        got: list[Candidate] = []
        for sid in sids:
            c = cs.get(f, sid, eid) if sid and eid else None
            if c is None:
                why = [x for e in cs.excluded if e.flow_id == f and e.ship_id == sid and e.equipment_id in (None, eid)
                       for x in e.reasons]
                reasons.append(f"{f}: kombinasi kapal {sid} × alat {eid} tidak ada di ruang keputusan"
                               + (f" ({'; '.join(why)})" if why else ""))
                break
            got.append(c)
        else:
            out[f] = got[0] if f not in sel.ship_by_flow_phase else got
    return out, reasons


def evaluate(cs: CandidateSet, sel: Selection) -> Evaluation:
    """NPV terdekomposisi untuk satu pilihan + TC, beban modal & O&M per kategori (cek terhadap calculate)."""
    case = cs.case
    p, h = case.params, case.horizon
    n, lead = h.years, h.construction_lead_years
    chosen, reasons = chosen_candidates(cs, sel)
    parts: list[ComponentEval] = []
    for comp in components(case):
        sub = {f: c for f, c in chosen.items() if first(c).terminal_id in comp}
        ce = evaluate_component(cs, comp, sub, sel.equipment_by_terminal, sel.waterside_mode)
        parts.append(ce)
        reasons += ce.reasons
    zero = [0.0] * n
    capital: dict[str, list[float]] = {storage.TOTAL: zero}
    om: dict[str, list[float]] = {storage.TOTAL: zero}

    def add(by: dict[str, list[float]], key: str, seq: list[float]) -> None:
        by[key] = [a + b for a, b in zip(by.get(key, zero), seq, strict=True)]

    for ce in parts:
        for a in ce.assets:
            c = agg.capital_charge(a.cost, lead, p.discount_rate, getattr(p.economic_life, a.life), n)
            o = agg.om_cost(a.cost, lead, p.om_rate_infra if a.om == "infra" else p.om_rate_equipment, n)
            cat = a.var.removeprefix("invest.")
            for by, seq in ((capital, c), (om, o)):
                add(by, cat, seq)
                add(by, storage.TOTAL, seq)
    tc = list(zero)
    for ch in chosen.values():
        ship_cost = flow_chain(cs, ch)[1]["shipcost.total"]
        assert isinstance(ship_cost, list)
        tc = [a + b for a, b in zip(tc, ship_cost, strict=True)]
    tc = [a + b + c for a, b, c in zip(tc, capital[storage.TOTAL], om[storage.TOTAL], strict=True)]
    pv_ship = {f: pv_ship_of(cs, c) for f, c in chosen.items()}
    npv = sum(pv_ship.values()) + sum(ce.pv for ce in parts)
    return Evaluation(sel, not reasons, reasons, npv, pv_ship, parts, tc, capital, om)


def baseline(cs: CandidateSet) -> Selection:
    """Pilihan plan acuan (Evolver K15 = `k15-excel`)."""
    plan = cs.plan
    if plan is None:
        raise ValueError("kasus tanpa plan acuan")
    return Selection(dict(plan.ship_by_flow), dict(plan.equipment_by_terminal), plan.waterside_mode,
                     {f: list(v) for f, v in plan.ship_by_flow_phase.items()})

