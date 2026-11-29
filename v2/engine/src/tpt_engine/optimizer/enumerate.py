"""§6.2 langkah 3 — enumerasi pembanding (Tahap 9a).

Luar: mode perairan × alat per terminal komponen × level kedalaman (`opt.depth_level`, partisi tepat: kapal penentu
terminal tepat di level itu). Dalam: penelusuran kapal per flow komponen.

- `full` — semua kombinasi kapal (instance kecil; pembanding brute force).
- `bnb` — branch & bound eksak dengan batas bawah `suku terkopel(flow yang sudah dipilih) + Σ min opt.pv_ship flow
  sisanya`. Sah karena suku terkopel tidak turun bila flow ditambahkan (tambatan ⌈Σ⌉, maks nEq, kapal penentu,
  kedalaman → trestle/keruk, truk, pipa, Σ penyimpanan; investasi lebih banyak/lebih awal tidak lebih murah) —
  syaratnya pola staging `phase` dan koefisien efektif κ · eskalasi tidak naik terhadap tahun bangun. Bila syarat
  tidak terpenuhi, `bnb` turun ke `full` (batas tidak sah untuk `incremental`: lookahead bisa membuat kebutuhan lebih
  besar dibangun lebih lambat).
- `argmin` per flow (PV pelayaran termurah) hanya optimum bila suku terkopel tidak bergantung pilihan kapal; di v2
  tidak (tambatan, penyimpanan, kapal penentu), jadi dipakai sebagai titik awal pencarian lokal (incumbent).

Antar komponen terminal hanya terkopel lewat mode perairan, sehingga optimum = min_mode Σ_komponen optimum komponen.
"""

from __future__ import annotations

import itertools
import time
import typing
from dataclasses import dataclass, field
from typing import Literal

from ..calc import invest, waterside
from ..domain.case import Case
from .candidates import MODES, Candidate, CandidateSet
from .evaluate import Selection, asset_coef, components, evaluate_component

Method = Literal["full", "bnb"]
EPS = 1e-6  # Rp; pemangkasan hanya bila batas bawah > incumbent + EPS (seri tetap ditelusuri)


@dataclass
class Stats:
    nodes: int = 0  # simpul yang dievaluasi (batas bawah parsial + daun)
    leaves: int = 0  # kombinasi lengkap yang dievaluasi
    pruned: int = 0
    seconds: float = 0.0
    proven: bool = True  # False bila batas simpul/waktu habis

    def merge(self, o: Stats) -> None:
        self.nodes += o.nodes
        self.leaves += o.leaves
        self.pruned += o.pruned
        self.seconds += o.seconds
        self.proven = self.proven and o.proven


@dataclass
class ComponentBest:
    terminals: tuple[str, ...]
    mode: str
    equipment: dict[str, str]
    ships: dict[str, str]
    value: float  # Σ opt.pv_ship + suku terkopel komponen
    depth: dict[str, float]  # kedalaman desain per terminal (level)
    stats: Stats


@dataclass
class EnumResult:
    selection: Selection | None
    npv: float | None
    method: str
    proven: bool
    by_mode: dict[str, float | None]
    parts: dict[str, list[ComponentBest]]  # mode → optimum per komponen
    stats: Stats = field(default_factory=Stats)


def bnb_valid(cs: CandidateSet) -> bool:
    """Syarat batas bawah monoton: staging `phase` dan κ · eskalasi tidak naik terhadap tahun bangun."""
    case = cs.case
    if (cs.plan.staging if cs.plan else "phase") != "phase":
        return False
    p, h = case.params, case.horizon
    if not p.apply_escalation:
        return True
    from ..calc.agg import Asset, LifeKey

    years = range(1 - h.construction_lead_years, h.years + 1)
    for life in typing.get_args(LifeKey):  # bukan model_fields: itu ikut memuat refs/note (galat bila eskalasi aktif)
        for om, e in (("infra", p.escalation_infra), ("equipment", p.escalation_equipment)):
            a = Asset("x", "x", life, om, "x")  # type: ignore[arg-type]
            k = [asset_coef(case, a, b) * invest.escalation(b, e, True) for b in years]
            if any(y > x + 1e-12 for x, y in itertools.pairwise(k)):
                return False
    return True


class _Search:
    """Penelusuran kapal per flow untuk satu komponen, mode, dan kombinasi alat."""

    def __init__(self, cs: CandidateSet, comp: tuple[str, ...], mode: str, equip: dict[str, str], method: Method,
                 deadline: float | None, node_limit: int | None, stats: Stats):
        self.cs, self.comp, self.mode, self.equip = cs, comp, mode, equip
        self.method, self.deadline, self.node_limit, self.stats = method, deadline, node_limit, stats
        self.w = cs.case.kek_site.waterside
        self.flows = [f for t in comp for f in cs.terminal_flows[t]]
        self.opts: dict[str, list[Candidate]] = {f: cs.options(f, equip[cs.terminal_of(f)]) for f in self.flows}
        self.best: tuple[float, dict[str, Candidate]] | None = None

    def depth(self, c: Candidate) -> float:
        return waterside.depth_required(c.ship.draft_m, self.w)

    def value(self, chosen: dict[str, Candidate]) -> float | None:
        """Σ pv_ship + suku terkopel; None bila tidak layak."""
        self.stats.nodes += 1
        ce = evaluate_component(self.cs, self.comp, chosen, self.equip, self.mode)
        if not ce.feasible:
            return None
        return sum(c.pv_ship for c in chosen.values()) + ce.pv

    def offer(self, chosen: dict[str, Candidate]) -> None:
        v = self.value(chosen)
        self.stats.leaves += 1
        if v is not None and (self.best is None or v < self.best[0] - EPS):
            self.best = (v, dict(chosen))

    def out_of_budget(self) -> bool:
        if self.node_limit is not None and self.stats.nodes >= self.node_limit:
            return True
        return self.deadline is not None and time.perf_counter() > self.deadline

    def local_search(self, start: dict[str, Candidate]) -> None:
        """Penurunan koordinat: ganti kapal satu flow selama NPV komponen turun (incumbent untuk bnb)."""
        cur = dict(start)
        cur_v = self.value(cur)
        if cur_v is None:
            return
        if self.best is None or cur_v < self.best[0] - EPS:
            self.best = (cur_v, dict(cur))
        improved = True
        while improved and not self.out_of_budget():
            improved = False
            for f in self.flows:
                for c in self.opts[f]:
                    if c is cur[f]:
                        continue
                    trial = {**cur, f: c}
                    v = self.value(trial)
                    if v is not None and v < cur_v - EPS:
                        cur, cur_v, improved = trial, v, True
            if self.best is None or cur_v < self.best[0] - EPS:
                self.best = (cur_v, dict(cur))

    def run(self, levels: dict[str, float] | None) -> None:
        """Telusuri kombinasi dengan kapal penentu tepat di `levels` per terminal (None = tanpa partisi level)."""
        opts = self.opts
        if levels is not None:
            opts = {f: [c for c in cs_ if self.depth(c) <= levels[self.cs.terminal_of(f)] + 1e-9]
                    for f, cs_ in opts.items()}
        if any(not o for o in opts.values()):
            return
        order = self.flows if self.method == "full" else self._order(opts)
        min_rest = [sum(opts[f][0].pv_ship for f in order[i:]) for i in range(len(order) + 1)]

        def reaches(i: int, chosen: dict[str, Candidate]) -> bool:
            if levels is None:
                return True
            for t, lv in levels.items():
                if any(abs(self.depth(c) - lv) < 1e-9 for f, c in chosen.items() if c.terminal_id == t):
                    continue
                if not any(abs(self.depth(c) - lv) < 1e-9 for f in order[i:] if self.cs.terminal_of(f) == t
                           for c in opts[f]):
                    return False
            return True

        def dfs(i: int, chosen: dict[str, Candidate], pv_sum: float) -> None:
            if self.out_of_budget():
                self.stats.proven = False
                return
            if not reaches(i, chosen):
                return
            if i == len(order):
                self.offer(chosen)
                return
            coupled = 0.0  # suku terkopel flow yang sudah dipilih (batas bawah untuk semua penerusnya)
            if self.method == "bnb" and chosen:
                v = self.value(chosen)
                if v is None or (self.best is not None and v + min_rest[i] > self.best[0] + EPS):
                    self.stats.pruned += 1
                    return
                coupled = v - pv_sum
            f = order[i]
            for c in opts[f]:
                if self.method == "bnb" and self.best is not None and \
                        coupled + pv_sum + c.pv_ship + min_rest[i + 1] > self.best[0] + EPS:
                    self.stats.pruned += 1
                    break  # urut pv naik: kandidat berikutnya lebih mahal
                chosen[f] = c
                dfs(i + 1, chosen, pv_sum + c.pv_ship)
                del chosen[f]

        dfs(0, {}, 0.0)

    def _order(self, opts: dict[str, list[Candidate]]) -> list[str]:
        """Flow dengan suku terkopel terbesar (berdiri sendiri, kapal termurah) dulu → batas bawah cepat kuat."""
        weight = {}
        for f in self.flows:
            ce = evaluate_component(self.cs, self.comp, {f: opts[f][0]}, self.equip, self.mode)
            weight[f] = ce.pv
        return sorted(self.flows, key=lambda f: -weight[f])


def _levels(cs: CandidateSet, comp: tuple[str, ...], opts: dict[str, list[Candidate]]) -> list[dict[str, float]]:
    w = cs.case.kek_site.waterside
    per: list[list[float]] = []
    for t in comp:
        ds = sorted({waterside.depth_required(c.ship.draft_m, w) for f in cs.terminal_flows[t] for c in opts.get(f, [])})
        per.append(ds or [0.0])
    return [dict(zip(comp, combo, strict=True)) for combo in itertools.product(*per)]


def optimize_component(cs: CandidateSet, comp: tuple[str, ...], mode: str, *, method: Method = "bnb",
                       by_level: bool = True, start: Selection | None = None, deadline: float | None = None,
                       node_limit: int | None = None) -> ComponentBest | None:
    """Optimum satu komponen terminal untuk satu mode perairan (None bila tidak ada kombinasi layak)."""
    t0 = time.perf_counter()
    stats = Stats()
    if method == "bnb" and not bnb_valid(cs):
        method = "full"
    best: tuple[float, dict[str, str], dict[str, Candidate]] | None = None
    equips = [cs.usable_equipment(t) for t in comp]
    for combo in itertools.product(*equips):
        eq = dict(zip(comp, combo, strict=True))
        s = _Search(cs, comp, mode, eq, method, deadline, node_limit, stats)
        if method == "bnb":
            starts = [{f: o[0] for f, o in s.opts.items() if o}]
            if start is not None and all(start.equipment_by_terminal.get(t) == eq[t] for t in comp):
                base = {f: cs.get(f, start.ship_by_flow.get(f, ""), eq[cs.terminal_of(f)]) for f in s.flows}
                if all(base.values()):
                    starts.append({f: c for f, c in base.items() if c})
            if best is not None:
                s.best = (best[0], {})  # batas atas global dari kombinasi alat sebelumnya
            for st in starts:
                if len(st) == len(s.flows):
                    s.local_search(st)
        lv = _levels(cs, comp, s.opts) if by_level else [None]
        for levels in lv:
            s.run(levels)
        if s.best is not None and s.best[1] and (best is None or s.best[0] < best[0] - EPS):
            best = (s.best[0], eq, s.best[1])
    stats.seconds = time.perf_counter() - t0
    if best is None:
        return None
    w = cs.case.kek_site.waterside
    depth = {t: max((waterside.depth_required(c.ship.draft_m, w) for c in best[2].values() if c.terminal_id == t),
                    default=0.0) for t in comp}
    return ComponentBest(comp, mode, best[1], {f: c.ship.id for f, c in best[2].items()}, best[0], depth, stats)


def optimize(cs: CandidateSet, *, method: Method = "bnb", modes: tuple[str, ...] = MODES, by_level: bool = True,
             time_limit: float | None = None, node_limit: int | None = None) -> EnumResult:
    """Optimum seluruh kasus: min_mode Σ_komponen optimum komponen. `proven` = False bila batas waktu/simpul habis."""
    t0 = time.perf_counter()
    deadline = t0 + time_limit if time_limit else None
    start = None
    if cs.plan is not None:
        start = Selection(dict(cs.plan.ship_by_flow), dict(cs.plan.equipment_by_terminal), cs.plan.waterside_mode)
    comps = components(cs.case)
    by_mode: dict[str, float | None] = {}
    parts: dict[str, list[ComponentBest]] = {}
    stats = Stats()
    best: tuple[float, str] | None = None
    for m in modes:
        res: list[ComponentBest] = []
        ok = True
        for comp in comps:
            if not any(cs.terminal_flows[t] for t in comp):
                continue
            cb = optimize_component(cs, comp, m, method=method, by_level=by_level, start=start, deadline=deadline,
                                    node_limit=node_limit)
            if cb is None:
                ok = False
                break
            stats.merge(cb.stats)
            res.append(cb)
        if not ok:
            by_mode[m] = None
            continue
        v = sum(cb.value for cb in res)
        by_mode[m] = v
        parts[m] = res
        if best is None or v < best[0] - EPS:
            best = (v, m)
    stats.seconds = time.perf_counter() - t0
    if best is None:
        return EnumResult(None, None, method, stats.proven, by_mode, parts, stats)
    m = best[1]
    ships = {f: s for cb in parts[m] for f, s in cb.ships.items()}
    equip = {t: e for cb in parts[m] for t, e in cb.equipment.items()}
    sel = Selection(ships, equip, m)  # type: ignore[arg-type]
    return EnumResult(sel, best[0], method, stats.proven, by_mode, parts, stats)


def subcase(case: Case, flow_ids: list[str]) -> Case:
    """Instance kecil: kasus dengan flow terpilih saja (flow acuan rasio harus ikut); plan disesuaikan."""
    keep = set(flow_ids)
    for f in case.flows:
        if f.id in keep and f.volume.mode == "ratio" and f.volume.basis_flow_id not in keep:
            raise ValueError(f"{f.id}: flow acuan rasio {f.volume.basis_flow_id} harus ikut")
    data = case.model_dump()
    data["flows"] = [f for f in data["flows"] if f["id"] in keep]
    for p in data["plans"]:
        p["ship_by_flow"] = {k: v for k, v in p["ship_by_flow"].items() if k in keep}
    return Case.model_validate(data)
