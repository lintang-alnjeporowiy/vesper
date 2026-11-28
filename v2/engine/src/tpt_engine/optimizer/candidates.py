"""§6.2 langkah 1 — prakalkulasi koefisien per (flow, kapal, alat terminal) (Tahap 9a).

Satu kandidat = satu flow dengan satu kapal feasible dan satu alat B/M di terminal flow itu. Rantai §5.1–5.4 (demand
bergantung kapal, operasi, biaya pelayaran) dan bagian per flow §5.5–5.6 (ship-days, berth-days, lama konsumsi,
kebutuhan penyimpanan per flow, arus Q) dihitung dengan fungsi `calc/` yang sama dengan `calculate()`
(`run._demand_side`, `run.voyage_chain`, `run.cost_chain`, `run.terminal_chain`, `run.storage_chain`), bukan `compare()`
yang berhenti di §5.4. Suku yang terkopel per terminal (tambatan, alat, kapal penentu, perairan, truk, pipa, total
penyimpanan, staging) dihitung `evaluate.py` dari kandidat terpilih.

Keputusan pengguna (2026-11-28): variabel keputusan = kapal per flow (`dv.ship`), alat per terminal (`dv.equip`) dan
mode perairan (`dv.waterside`); kecepatan = Vs (slot kecepatan [v] belum dipakai) dan pola staging + θ dari plan
acuan; satu kapal untuk seluruh horizon (opsi ganti per fase = Tahap 9b). Kombinasi yang gagal — kapal tidak feasible
(bukan sekadar compatible), D_TEU tak terhitung, `VoyageError`, `CostError` — **dibuang** dari ruang keputusan dengan
alasan dicatat (`CandidateSet.excluded`), supaya kombinasi gagal tidak tampak murah karena biayanya hilang.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..calc import agg, demand, run, shipcost, storage, vessel, voyage, waterside
from ..calc.run import Value
from ..domain.case import Case, Plan, Ship, teu_forms

#: mode perairan (`dv.waterside`)
MODES: tuple[str, ...] = waterside.OPTIONS


@dataclass
class Candidate:
    """`opt.candidate` — satu (flow, kapal, alat) layak beserta koefisien per flow."""

    flow_id: str
    ship: Ship
    equipment_id: str
    terminal_id: str
    unit: str
    chain: dict[str, Value]  # voyage_chain + cost_chain (id registry → angka / seri), sama dengan calculate()
    d_unit: list[float]  # D dalam satuan kapal (TEU untuk petikemas)
    values: dict[str, Value]  # nilai per flow lain (cargo.*, terminal.ship_days/berth_days, storage.* per flow)
    pv_ship: float  # `opt.pv_ship` — Σ_t shipcost.total[t] / (1 + r)^t
    warnings: list[str] = field(default_factory=list)

    @property
    def ship_id(self) -> str:
        return self.ship.id

    @property
    def key(self) -> tuple[str, str, str]:
        return self.flow_id, self.ship.id, self.equipment_id

    def series(self, var: str) -> list[float]:
        v = self.chain.get(var, self.values.get(var))
        assert isinstance(v, list), var
        return v

    @property
    def active(self) -> list[bool]:
        """Tahun dengan pelayaran (F > 0)."""
        return [f > 0 for f in self.series("voyage.freq")]


@dataclass
class Excluded:
    """Kombinasi yang dibuang dari ruang keputusan beserta alasannya."""

    flow_id: str
    ship_id: str
    equipment_id: str | None
    reasons: list[str]
    pv_ship: float | None = None  # kapal gugur kelayakan: PV pelayaran seandainya dipakai (min atas alat), penjelasan


@dataclass
class CandidateSet:
    """Ruang keputusan hasil prakalkulasi."""

    case: Case
    plan: Plan | None  # plan acuan: staging, θ, dan baseline (Evolver = k15-excel)
    terminal_flows: dict[str, list[str]]  # terminal → flow (urut kasus)
    equipment: dict[str, list[str]]  # terminal → alat B/M kandidat
    candidates: dict[tuple[str, str, str], Candidate]
    excluded: list[Excluded]
    seconds: float  # waktu prakalkulasi

    @property
    def flows(self) -> list[str]:
        return [f for fs in self.terminal_flows.values() for f in fs]

    def terminal_of(self, flow_id: str) -> str:
        return next(t for t, fs in self.terminal_flows.items() if flow_id in fs)

    def options(self, flow_id: str, equipment_id: str) -> list[Candidate]:
        """Kandidat flow untuk alat terminal tertentu, urut PV biaya pelayaran naik."""
        return sorted((c for c in self.candidates.values() if c.flow_id == flow_id and c.equipment_id == equipment_id),
                      key=lambda c: c.pv_ship)

    def ships(self, flow_id: str) -> list[str]:
        """Kapal yang punya minimal satu kandidat untuk flow (urut kasus)."""
        have = {c.ship.id for c in self.candidates.values() if c.flow_id == flow_id}
        return [s.id for s in self.case.ships if s.id in have]

    def get(self, flow_id: str, ship_id: str, equipment_id: str) -> Candidate | None:
        return self.candidates.get((flow_id, ship_id, equipment_id))

    def usable_equipment(self, terminal_id: str) -> list[str]:
        """Alat yang bisa melayani semua flow terminal (setiap flow punya ≥ 1 kandidat dengan alat itu)."""
        fs = self.terminal_flows[terminal_id]
        return [e for e in self.equipment[terminal_id]
                if all(any(c.flow_id == f and c.equipment_id == e for c in self.candidates.values()) for f in fs)]

    def size(self, terminal_id: str | None = None) -> int:
        """Ukuran enumerasi penuh (kombinasi kapal × alat), seluruh kasus atau satu terminal; mode perairan tidak
        termasuk (× len(MODES))."""
        terms = [terminal_id] if terminal_id else list(self.terminal_flows)
        total = 1
        for t in terms:
            n = 0
            for e in self.equipment[t]:
                k = 1
                for f in self.terminal_flows[t]:
                    k *= len(self.options(f, e))
                n += k
            total *= n
        return total


def depth_levels(cs: CandidateSet, terminal_id: str) -> list[float]:
    """`opt.depth_level` — level kedalaman diskret terminal: kedalaman perlu (`depth_rule`) untuk setiap draft distinct
    kapal kandidat flow terminal itu, naik. Kapal penentu = maks draft kapal terpilih, jadi kedalaman desain selalu
    salah satu level ini (keputusan 2026-11-28)."""
    w = cs.case.kek_site.waterside
    drafts = {c.ship.draft_m for c in cs.candidates.values() if c.terminal_id == terminal_id}
    return sorted({waterside.depth_required(t, w) for t in drafts})


def build_candidates(case: Case, plan_id: str | None = None, *, ships: dict[str, list[str]] | None = None,
                     equipment: dict[str, list[str]] | None = None) -> CandidateSet:
    """`opt.candidate` + `opt.pv_ship` untuk setiap (flow, kapal feasible, alat terminal).

    `ships` (flow → id kapal) dan `equipment` (terminal → id alat) membatasi ruang (instance kecil); kosong = semua
    kapal kasus dan semua alat dengan `terminal_id` terminal itu."""
    t0 = time.perf_counter()
    pid, _, _ = run.resolve_plan(case, plan_id, None)
    plan = next((p for p in case.plans if p.id == pid), None)
    series = demand.project_flows(case)
    r = case.params.discount_rate
    teu = teu_forms(case)
    term_flows: dict[str, list[str]] = {t.id: [] for t in case.kek_site.terminals}
    equip: dict[str, list[str]] = {}
    for t in case.kek_site.terminals:
        allowed = (equipment or {}).get(t.id)
        equip[t.id] = [e.id for e in case.equipment if e.terminal_id == t.id and (allowed is None or e.id in allowed)]
    cands: dict[tuple[str, str, str], Candidate] = {}
    excluded: list[Excluded] = []
    for f in case.flows:
        try:
            term = voyage.terminal_of(case, f)
        except voyage.VoyageError as e:
            excluded.append(Excluded(f.id, "", None, [str(e)]))
            continue
        term_flows[term.id].append(f.id)
        unit: run.ShipUnit = "TEU" if f.cargo_form in teu else "ton"
        allowed_ships = (ships or {}).get(f.id)
        for ship in case.ships:
            if allowed_ships is not None and ship.id not in allowed_ships:
                continue
            if not vessel.compatible(case, f, ship):
                continue
            feas = vessel.feasibility(case, f, ship)
            if not feas.ok:
                excluded.append(Excluded(f.id, ship.id, None, feas.reasons,
                                         _pv_if_used(case, f, ship, unit, series[f.id], equip[term.id], r)))
                continue
            vals: dict[str, dict[str, Value]] = {}
            warn: list[str] = []
            tpt, d_unit = run._demand_side(case, f, ship, series[f.id], unit, vals, warn)
            if d_unit is None:
                excluded.append(Excluded(f.id, ship.id, None, warn or ["D satuan kapal tidak bisa dihitung"]))
                continue
            for eid in equip[term.id]:
                try:
                    ch = run.voyage_chain(case, f, ship, eid, d_unit, unit, tpt)
                    costs, _ = run.cost_chain(case, f, ship, ch, unit, series[f.id])
                except (voyage.VoyageError, shipcost.CostError) as e:
                    excluded.append(Excluded(f.id, ship.id, eid, [str(e)]))
                    continue
                chain = {**ch, **costs}
                w2 = list(warn)
                per = {k: v[f.id] for k, v in vals.items() if f.id in v}
                pair: run.Chains = {f.id: ([ship] * case.horizon.years, chain)}
                for k, v in run.terminal_chain(case, pair).items():
                    if f.id in v:
                        per[k] = v[f.id]
                for k, v in run.storage_chain(case, {f.id: d_unit}, pair, w2).items():
                    if f.id in v:
                        per[k] = v[f.id]
                total = chain["shipcost.total"]
                assert isinstance(total, list)
                cands[(f.id, ship.id, eid)] = Candidate(f.id, ship, eid, term.id, unit, chain, d_unit, per,
                                                        agg.npv(total, r), w2)
    return CandidateSet(case, plan, term_flows, equip, cands, excluded, time.perf_counter() - t0)


def _pv_if_used(case: Case, f, ship: Ship, unit: run.ShipUnit, series: list[float], equipment: list[str],
                rate: float) -> float | None:
    """PV biaya pelayaran kapal yang gugur kelayakan seandainya dipakai (min atas alat; None bila tak terhitung)."""
    tpt, d_unit = run._demand_side(case, f, ship, series, unit, {}, [])
    if d_unit is None:
        return None
    best: float | None = None
    for eid in equipment:
        try:
            ch = run.voyage_chain(case, f, ship, eid, d_unit, unit, tpt)
            costs, _ = run.cost_chain(case, f, ship, ch, unit, series)
        except (voyage.VoyageError, shipcost.CostError):
            continue
        tot = costs["shipcost.total"]
        assert isinstance(tot, list)
        v = agg.npv(tot, rate)
        best = v if best is None else min(best, v)
    return best


def storage_facility(case: Case, cargo_form: str) -> str | None:
    """Fasilitas penyimpanan bentuk muatan (cy untuk petikemas)."""
    return "cy" if cargo_form in teu_forms(case) else storage.FACILITY.get(cargo_form)
