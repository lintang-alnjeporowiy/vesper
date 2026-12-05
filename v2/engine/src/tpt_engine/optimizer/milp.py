"""§6.2 langkah 2 — MILP HiGHS (`highspy`) atas koefisien kandidat 9a (Tahap 9b).

Objektif = NPV terdekomposisi evaluator 9a (`evaluate.py`): Σ opt.pv_ship · x + Σ item Σ_tahap penambahan · harga ·
eskalasi · (κ_modal + κ_O&M). Satuan objektif di solver = Rp miliar (numerik), dilaporkan kembali dalam Rp.

Variabel (indeks tahun y = 1..T, tahap p = horizon.phases, grup kapal g = satu untuk 20 th atau per tahap):
- `x[f,g,c]` biner — kandidat c = (kapal, alat) untuk flow f di grup g; Σ_c x = 1; x ≤ z[τ, alat c].
- `z[τ,e]` biner — alat terminal (Σ = 1); `w[m]` biner — mode perairan (Σ = 1).
- `N[τ,y]` bulat — tambatan: BOR·WD·N ≥ Σ berth-days · x, N[y] ≥ N[y−1] (= ⌈⌉ tidak pernah turun saat minimisasi).
- `μT[τ,y,q]` ∈ [0,1] — [maks nEq kapal aktif s.d. y ≥ q] (ATAU, kumulatif); alat terminal
  `A[τ,y] = Σ_q Δq · πA[τ,y,q]`, πA ≥ N − U(1 − μT) (produk bulat × indikator, eksak).
- `λ[τ,m,ℓ]` biner — level kedalaman terminal = kedalaman perlu kapal terdalam terpilih (Σ_ℓ λ = w_m; x ≤ Σ λ level
  ≥ kedalaman kapal; λ ≤ Σ x kapal tepat di level itu → level = maks, eksak untuk biaya apa pun); level tidak layak
  untuk mode m (x* tak tercapai, trestle > panjang maks) = 0. Trestle (desain akhir horizon, dibangun bersama tambatan
  pertama — tahun tetap) dan panjang pipa = linear di λ.
- keruk = p_dr · L_kolam(maks LOA) · 1,5 · maks B · (D_ℓ − kedalaman ujung) · K(N), K = Σ_p penambahan tambatan · κ:
  dipecah menjadi kenaikan level LOA (`u`) × kenaikan level B (`v`) × λ, tiap suku `ψ ≥ K − K̄ · (3 − λ − u − v)`.
- truk = maks truk/alat(e, jarak trestle, arah flow aktif) × min(A[τ,y], maks nEq bentuk · ⌈Σ shipDays / WD⌉): biner
  `δ[F,y]` memilih suku min, `TR[F,p] ≥ per · cr − T̄ · (2 − z_e − Σ λ grup)`.
- pipa = trestle(λ) + Σ_c LOA_c · ρ[f,c,p], ρ ≥ N − U(1 − x); penyimpanan & alat lapangan: kapasitas per tahap
  `S_p ≥ Σ kebutuhan per flow · x` (tahun di tahap p), S_p ≥ S_{p−1}; alat lapangan bulat.
- staging `phase`: kapasitas tahap = kebutuhan di akhir tahap, penambahan × koefisien (koefisien ditelusupkan ke
  kapasitas: k_p − k_{p+1} ≥ 0 bila κ · eskalasi tidak naik → eksak saat minimisasi).

Eksak untuk staging `phase` dan κ · eskalasi yang tidak naik terhadap tahun bangun (`enumerate.bnb_valid`); selain itu
MILP **didekati** (memakai staging per tahap) dan solusi dievaluasi ulang dengan evaluator pada staging asli
(keputusan pengguna 2026-11-28). Seri: solusi dikembalikan ke pilihan plan acuan bila NPV evaluator tidak naik lebih
dari ε = 1 Rp (ε di objektif tidak bermakna numerik pada skala Rp 10¹⁴).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace

import highspy
import numpy as np

from ..calc import agg, invest, run, storage, vessel, waterside
from ..calc.run import STORAGE_CAPACITY_VAR
from ..domain.case import teu_forms
from .candidates import MODES, Candidate, CandidateSet, storage_facility
from .enumerate import bnb_valid
from .evaluate import Evaluation, Selection, asset_coef, baseline, components, evaluate

SCALE = 1e9  # Rp → Rp miliar di solver
TIE_EPS = 1.0  # Rp


@dataclass
class MilpOptions:
    time_limit: float = 60.0  # s (keputusan pengguna 2026-11-28)
    mip_gap: float = 0.001  # 0,1 %
    phased: bool = False  # opsi ganti kapal per fase
    modes: tuple[str, ...] = MODES
    tie_break: bool = True
    fix_equipment: dict[str, str] = field(default_factory=dict)  # terminal → alat dikunci
    exclude: dict[str, list[str]] = field(default_factory=dict)  # flow → kapal dilarang (semua fase)
    threads: int | None = None


@dataclass
class TracePoint:
    """`opt.trace` — satu titik konvergensi: waktu, incumbent (Rp), batas bawah (Rp), gap relatif."""

    time: float
    incumbent: float | None
    bound: float | None
    gap: float | None
    source: str  # improving | log | final


@dataclass
class MilpResult:
    selection: Selection | None
    status: str
    objective: float | None  # objektif MILP, Rp
    bound: float | None  # batas bawah dual, Rp
    gap: float | None
    exact: bool  # model eksak (objektif = evaluator untuk solusi apa pun)
    evaluation: Evaluation | None  # evaluasi ulang solusi akhir (setelah tie-break)
    milp_npv: float | None  # NPV evaluator untuk solusi MILP sebelum tie-break
    trace: list[TracePoint]
    seconds: float
    size: dict[str, int]
    notes: list[str] = field(default_factory=list)


# ─── pembangun model ────────────────────────────────────────────────────────────────────────────────────────────────
class _Model:
    def __init__(self) -> None:
        self.lb: list[float] = []
        self.ub: list[float] = []
        self.cost: list[float] = []
        self.integer: list[bool] = []
        self.rows: list[tuple[float, float, dict[int, float]]] = []

    def var(self, lb: float = 0.0, ub: float = math.inf, cost: float = 0.0, integer: bool = False) -> int:
        self.lb.append(lb)
        self.ub.append(ub)
        self.cost.append(cost)
        self.integer.append(integer)
        return len(self.lb) - 1

    def binary(self, cost: float = 0.0, ub: float = 1.0) -> int:
        return self.var(0.0, ub, cost, True)

    def add_cost(self, v: int, c: float) -> None:
        self.cost[v] += c

    def clean(self, tol: float = 1e-9) -> None:
        """Biaya ~0 sisa pengurangan floating (koefisien tahap ditelusupkan) → 0."""
        self.cost = [0.0 if abs(c) < tol else c for c in self.cost]

    def row(self, terms: dict[int, float], lo: float = -math.inf, hi: float = math.inf) -> None:
        t = {k: v for k, v in terms.items() if v != 0.0}
        if t or lo > 0 or hi < 0:
            self.rows.append((lo, hi, t))

    def ge(self, terms: dict[int, float], rhs: float = 0.0) -> None:
        self.row(terms, rhs, math.inf)

    def le(self, terms: dict[int, float], rhs: float = 0.0) -> None:
        self.row(terms, -math.inf, rhs)

    def eq(self, terms: dict[int, float], rhs: float) -> None:
        self.row(terms, rhs, rhs)

    def lp(self) -> highspy.HighsLp:
        lp = highspy.HighsLp()
        n, m = len(self.lb), len(self.rows)
        inf = highspy.kHighsInf
        lp.num_col_, lp.num_row_ = n, m
        lp.col_cost_ = np.array(self.cost, dtype=float)
        lp.col_lower_ = np.array(self.lb, dtype=float)
        lp.col_upper_ = np.array([inf if u == math.inf else u for u in self.ub], dtype=float)
        lp.row_lower_ = np.array([-inf if lo == -math.inf else lo for lo, _, _ in self.rows], dtype=float)
        lp.row_upper_ = np.array([inf if hi == math.inf else hi for _, hi, _ in self.rows], dtype=float)
        start, index, value = [0], [], []
        for _, _, t in self.rows:
            for k, v in sorted(t.items()):
                index.append(k)
                value.append(v)
            start.append(len(index))
        a = lp.a_matrix_
        a.format_ = highspy.MatrixFormat.kRowwise
        a.num_row_, a.num_col_ = m, n
        a.start_ = np.array(start, dtype=np.int32)
        a.index_ = np.array(index, dtype=np.int32)
        a.value_ = np.array(value, dtype=float)
        lp.integrality_ = [highspy.HighsVarType.kInteger if i else highspy.HighsVarType.kContinuous
                           for i in self.integer]
        return lp


def _add(d: dict[int, float], k: int, v: float) -> None:
    d[k] = d.get(k, 0.0) + v


def telescoped(k: list[float]) -> list[float]:
    """Koefisien penambahan per tahap → koefisien kapasitas terpasang tahap: k_p − k_{p+1} (k_{P+1} = 0)."""
    return [a - (k[i + 1] if i + 1 < len(k) else 0.0) for i, a in enumerate(k)]


@dataclass
class Built:
    model: _Model
    x: dict[tuple[str, int, tuple[str, str, str]], int]
    z: dict[tuple[str, str], int]
    w: dict[str, int]
    groups: int
    notes: list[str]


def build(cs: CandidateSet, opts: MilpOptions, fix: Selection | None = None) -> Built:
    """Model MILP lengkap (semua terminal; antar komponen hanya w). `fix` mengunci x, z, w ke satu pilihan (test:
    objektif MILP = evaluator untuk solusi apa pun)."""
    case = cs.case
    p, h = case.params, case.horizon
    n, lead, r = h.years, h.construction_lead_years, p.discount_rate
    site = case.kek_site
    wcond = site.waterside
    phases = sorted(h.phases, key=lambda ph: ph.start_year)
    ends = [min(ph.end_year, n) - 1 for ph in phases]  # indeks tahun akhir tahap
    build_year = [ph.start_year - lead for ph in phases]
    phase_y = run.phase_of_year(case)
    group_y = phase_y if opts.phased else [0] * n
    n_groups = len(phases) if opts.phased else 1
    years_of_phase = [[y for y in range(n) if phase_y[y] == i] for i in range(len(phases))]
    notes: list[str] = []
    warn: list[str] = []
    m = _Model()

    def k_series(life: agg.LifeKey, om: agg.OmKind, esc_rate: float, price: float) -> list[float]:
        a = agg.Asset("x", "x", life, om, "x")
        return [price * invest.escalation(b, esc_rate, p.apply_escalation) * asset_coef(case, a, b) / SCALE
                for b in build_year]

    e_inf, e_eq = p.escalation_infra, p.escalation_equipment
    flows = {f.id: f for f in case.flows}
    teu = teu_forms(case)

    # ── pilihan: x, z, w ──
    w = {mo: m.binary(ub=1.0 if mo in opts.modes else 0.0) for mo in MODES}
    m.eq(dict.fromkeys(w.values(), 1.0), 1.0)
    if fix is not None:
        for mo, v in w.items():
            if mo != fix.waterside_mode:
                m.ub[v] = 0.0
    z: dict[tuple[str, str], int] = {}
    for t, fs in cs.terminal_flows.items():
        if not fs:
            continue
        for e in cs.usable_equipment(t):
            locked = fix.equipment_by_terminal.get(t) if fix is not None else opts.fix_equipment.get(t)
            z[(t, e)] = m.binary(ub=0.0 if locked not in (None, e) else 1.0)
        m.eq({z[(t, e)]: 1.0 for e in cs.usable_equipment(t)}, 1.0)
    x: dict[tuple[str, int, tuple[str, str, str]], int] = {}
    cand: dict[str, list[Candidate]] = {}
    for f in cs.flows:
        t = cs.terminal_of(f)
        cand[f] = [c for e in cs.usable_equipment(t) for c in cs.options(f, e)]
        for g in range(n_groups):
            ys = [y for y in range(n) if group_y[y] == g]
            for c in cand[f]:
                pv = sum(c.series("shipcost.total")[y] / (1.0 + r) ** (y + 1) for y in ys) / SCALE
                v = x[(f, g, c.key)] = m.binary(pv, ub=0.0 if c.ship_id in opts.exclude.get(f, ()) else 1.0)
                m.le({v: 1.0, z[(t, c.equipment_id)]: -1.0})
            m.eq({x[(f, g, c.key)]: 1.0 for c in cand[f]}, 1.0)
            if fix is not None:
                want = (fix.ship_by_flow_phase.get(f) or [fix.ship_by_flow.get(f)] * len(phases))
                for c in cand[f]:
                    if c.ship_id != want[g if opts.phased else 0]:
                        m.ub[x[(f, g, c.key)]] = 0.0

    def xs_at(f: str, y: int) -> list[tuple[Candidate, int]]:
        return [(c, x[(f, group_y[y], c.key)]) for c in cand[f]]

    active = {f: cand[f][0].active for f in cs.flows if cand[f]}
    g_active = {(f, g): any(active[f][y] for y in range(n) if group_y[y] == g) for f in active for g in range(n_groups)}

    def val(c: Candidate, var: str, y: int) -> float:
        s = c.values.get(var, c.chain.get(var))
        return float(s[y]) if isinstance(s, list) else 0.0

    # ── per terminal ──
    pi_a: dict[tuple[str, int], dict[int, float]] = {}  # (τ, y) → ekspresi A[τ,y]
    n_var: dict[tuple[str, int], int] = {}
    lam: dict[tuple[str, str, int], int] = {}
    trestle_len: dict[str, dict[tuple[str, int], float]] = {}
    p_tr = run._price(case, site.trestle.unit_price_key, warn)
    p_dr = run._price(case, site.trestle_dredge.unit_price_key, warn)
    theta = cs.plan.trestle_fraction if cs.plan else None
    for term in site.terminals:
        t = term.id
        # Tahap 14a: flow tanpa pelayaran di seluruh horizon (F = 0, mis. demand sangat kecil) tidak butuh fasilitas
        fs = [f for f in cs.terminal_flows[t] if f in active and any(active[f])]
        if not fs:
            continue
        cap = p.bor_max * p.working_days_per_year
        tot_max = [sum(max(val(c, "terminal.berth_days", y) for c in cand[f]) for f in fs) for y in range(n)]
        u_n = max(1, math.ceil(max(tot_max) / cap - 1e-9))
        for y in range(n):
            nv = n_var[(t, y)] = m.var(0, u_n, integer=True)
            terms = {nv: cap}
            for f in fs:
                for c, xv in xs_at(f, y):
                    _add(terms, xv, -val(c, "terminal.berth_days", y))
            m.ge(terms)
            if y:
                m.ge({nv: 1.0, n_var[(t, y - 1)]: -1.0})
        # tambatan
        if term.berth_price_key:
            up = next((u for u in case.unit_prices if u.key == term.berth_price_key), None)
            pr = run._price(case, term.berth_price_key, warn) * invest.berth_quantity(1.0, term, up.unit if up else "unit")
            for i, k in enumerate(telescoped(k_series("berth", "infra", e_inf, pr))):
                m.add_cost(n_var[(t, ends[i])], k)
        # nEq kumulatif → alat terminal A = N · maks nEq
        neqs = {c.key: int(vessel.n_equipment(c.ship, case.equipment_rules, t)) for f in fs for c in cand[f]}
        qv = sorted(set(neqs.values()))
        dq = [q - (qv[i - 1] if i else 0) for i, q in enumerate(qv)]
        # μ[y][q] = [maks nEq kapal aktif s.d. tahun y ≥ q]: naik di y, turun di q; x_c ≤ μ[tahun aktif pertama
        # grup][q(c)] cukup karena kumulatif (satu baris pendek per kandidat)
        qi_of = {k: qv.index(v) for k, v in neqs.items()}
        mu = [[m.var(0.0, 1.0) for _ in qv] for _ in range(n)]
        for y in range(n):
            for qi in range(len(qv)):
                if y:
                    m.ge({mu[y][qi]: 1.0, mu[y - 1][qi]: -1.0})
                if qi + 1 < len(qv):
                    m.ge({mu[y][qi]: 1.0, mu[y][qi + 1]: -1.0})
        for f in fs:
            for g in range(n_groups):
                ys = [y for y in range(n) if group_y[y] == g and active[f][y]]
                if ys:
                    for c in cand[f]:
                        m.ge({mu[ys[0]][qi_of[c.key]]: 1.0, x[(f, g, c.key)]: -1.0})
        for y in range(n):
            expr: dict[int, float] = {}
            for qi in range(len(qv)):
                pa = m.var(0.0)
                m.ge({pa: 1.0, n_var[(t, y)]: -1.0, mu[y][qi]: -float(u_n)}, -float(u_n))
                expr[pa] = float(dq[qi])
            pi_a[(t, y)] = expr
        big_a = float(u_n * qv[-1])
        crane_price = {e: next(q for q in case.equipment if q.id == e).price_usd * p.usd_rate
                       for e in cs.usable_equipment(t)}
        for e, pr in crane_price.items():
            ks = telescoped(k_series("handling", "equipment", e_eq, pr))
            prev = None
            for i in range(len(phases)):
                hv = m.var(0.0, cost=ks[i])
                terms = {hv: 1.0, z[(t, e)]: -big_a}
                for k, v in pi_a[(t, ends[i])].items():
                    _add(terms, k, -v)
                m.ge(terms, -big_a)
                if prev is not None:
                    m.ge({hv: 1.0, prev: -1.0})
                prev = hv
        # kedalaman: level, trestle, keruk
        depth_c = {c.key: waterside.depth_required(c.ship.draft_m, wcond) for f in fs for c in cand[f]}
        levels = sorted(set(depth_c.values()))
        first_y = min(y for f in fs for y in range(n) if active[f][y])
        p_first = next(i for i in range(len(phases)) if ends[i] >= first_y)
        y0 = build_year[p_first]
        tr_pv = asset_coef(case, agg.Asset("x", "x", "waterside", "infra", "x"), y0) * \
            invest.escalation(y0, e_inf, p.apply_escalation) / SCALE
        design: dict[tuple[str, int], tuple[float, float]] = {}  # (m, ℓ) → (panjang trestle, g = D − ujung)
        for mo in MODES:
            for li, d in enumerate(levels):
                lv = lam[(t, mo, li)] = m.binary()
                ln = waterside.trestle_length(mo, waterside.x_star(site.bathymetry, d),
                                              site.trestle_dredge.trestle_length_m, theta)
                ok = ln is not None and not (site.trestle.max_length_m is not None and
                                             ln > site.trestle.max_length_m + 1e-9)
                if not ok or mo not in opts.modes:
                    m.ub[lv] = 0.0
                    continue
                assert ln is not None
                tip = waterside.depth_at(site.bathymetry, ln)
                design[(mo, li)] = (ln, max(0.0, d - tip))
                m.add_cost(lv, ln * term.trestle_width_m * p_tr * tr_pv)
            m.eq({**{lam[(t, mo, li)]: 1.0 for li in range(len(levels))}, w[mo]: -1.0}, 0.0)
        trestle_len[t] = {k: v[0] for k, v in design.items()}
        # ζ[ℓ] = Σ_m Σ_{ℓ' ≥ ℓ} λ[m,ℓ'] (level terpilih ≥ ℓ); kapal c → x_c ≤ ζ[level(c)]; level harus tercapai
        zeta = [m.var(0.0, 1.0) for _ in levels]
        for li in range(len(levels)):
            terms = {zeta[li]: 1.0, **{lam[(t, mo, li)]: -1.0 for mo in MODES}}
            if li + 1 < len(levels):
                terms[zeta[li + 1]] = -1.0
            m.eq(terms, 0.0)
        li_of = {k: levels.index(v) for k, v in depth_c.items()}
        attain: list[dict[int, float]] = [{lam[(t, mo, li)]: 1.0 for mo in MODES} for li in range(len(levels))]
        for f in fs:
            for g in range(n_groups):
                if not g_active[(f, g)]:
                    continue
                for c in cand[f]:
                    xv = x[(f, g, c.key)]
                    m.le({xv: 1.0, zeta[li_of[c.key]]: -1.0})
                    _add(attain[li_of[c.key]], xv, -1.0)
        for row in attain:
            m.le(row)
        # keruk
        kd = k_series("waterside", "infra", e_inf, SCALE)  # tanpa satuan (κ · eskalasi); Rp di koefisien ψ
        kd_t = telescoped(kd)
        k_expr = {n_var[(t, ends[i])]: kd_t[i] for i in range(len(phases))}
        k_bar = u_n * max(kd)
        loas = sorted({c.ship.loa_m for f in fs for c in cand[f]})
        beams = sorted({c.ship.beam_m for f in fs for c in cand[f]})

        def level_vars(vals: list[float], attr: str, fs: list[str] = fs) -> list[int]:
            """u[i] = [maks dimensi kapal terpilih ≥ vals[i]] (turun di i); x_c ≤ u[i(c)]."""
            out = [m.var(0.0, 1.0) for _ in vals]
            for i in range(len(vals) - 1):
                m.ge({out[i]: 1.0, out[i + 1]: -1.0})
            for f in fs:
                for g in range(n_groups):
                    if g_active[(f, g)]:
                        for c in cand[f]:
                            m.ge({out[vals.index(getattr(c.ship, attr))]: 1.0, x[(f, g, c.key)]: -1.0})
            return out

        quay = term.berth_layout == "quay"
        u_vars = [] if quay else level_vars(loas, "loa_m")
        v_vars = level_vars(beams, "beam_m")
        da = [term.berth_unit_length_m] if quay else \
            [waterside.pocket_length(term, a) - (waterside.pocket_length(term, loas[i - 1]) if i else 0.0)
             for i, a in enumerate(loas)]
        db = [waterside.pocket_width(b) - (waterside.pocket_width(beams[j - 1]) if j else 0.0) for j, b in enumerate(beams)]
        for (mo, li), (_, gdep) in design.items():
            if gdep <= 0 or p_dr <= 0:
                continue
            reach = [c for f in fs for c in cand[f] if depth_c[c.key] <= levels[li] + 1e-9]
            max_loa = max(c.ship.loa_m for c in reach)
            max_beam = max(c.ship.beam_m for c in reach)
            for i in range(len(da)):
                if not quay and loas[i] > max_loa + 1e-9:
                    continue
                for j in range(len(db)):
                    if beams[j] > max_beam + 1e-9:
                        continue
                    coef = p_dr * gdep * da[i] * db[j] / SCALE
                    psi = m.var(0.0, cost=coef)
                    terms = {psi: 1.0, lam[(t, mo, li)]: -k_bar, v_vars[j]: -k_bar}
                    rhs = -2.0 * k_bar
                    if not quay:
                        terms[u_vars[i]] = -k_bar
                        rhs = -3.0 * k_bar
                    for k, v in k_expr.items():
                        _add(terms, k, -v)
                    m.ge(terms, rhs)
        # pipa (flow curah cair)
        for f in fs:
            if storage.FACILITY.get(flows[f].cargo_form) != "liquid" or not case.storage.liquid.pipe_price_key:
                continue
            pr = run._price(case, case.storage.liquid.pipe_price_key, warn)
            ks = telescoped(k_series("pipeline", "infra", e_inf, pr))
            prev = None
            first_f = min(y for y in range(n) if active[f][y])
            for i in range(len(phases)):
                pv = m.var(0.0, cost=ks[i])
                if prev is not None:
                    m.ge({pv: 1.0, prev: -1.0})
                prev = pv
                if ends[i] < first_f:
                    continue
                terms = {pv: 1.0}
                for (mo, li), ln in trestle_len[t].items():
                    _add(terms, lam[(t, mo, li)], -ln)
                for c, xv in xs_at(f, ends[i]):
                    rho = m.var(0.0)
                    m.ge({rho: 1.0, n_var[(t, ends[i])]: -1.0, xv: -float(u_n)}, -float(u_n))
                    _add(terms, rho, -c.ship.loa_m)
                m.ge(terms)

    # ── penyimpanan per fasilitas ──
    sp = case.storage
    fac_key = {"cy": sp.container_yard.unit_price_key, "gc": sp.general_cargo.unit_price_key,
               "bulk": sp.dry_bulk.unit_price_key, "liquid": sp.liquid.unit_price_key}
    for fac, var in STORAGE_CAPACITY_VAR.items():
        fs = [f for f in active if storage_facility(case, flows[f].cargo_form) == fac]
        if not fs or not fac_key[fac]:
            continue
        ks = telescoped(k_series("storage", "infra", e_inf, run._price(case, fac_key[fac], warn)))
        prev = None
        for i in range(len(phases)):
            sv = m.var(0.0, cost=ks[i])
            if prev is not None:
                m.ge({sv: 1.0, prev: -1.0})
            prev = sv
            for y in years_of_phase[i]:
                terms = {sv: 1.0}
                for f in fs:
                    for c, xv in xs_at(f, y):
                        _add(terms, xv, -val(c, var, y))
                m.ge(terms)
    # ── alat lapangan ──
    hours = p.working_days_per_year * p.working_hours_per_day
    for eq in sp.yard_equipment:
        if eq.role != "yard" or not eq.unit_price_key:
            continue
        fs = [f for f in active if flows[f].cargo_form == eq.cargo_form]
        if not fs:
            continue
        mult = 1.0 + sp.container_yard.empty_share if eq.cargo_form in teu else 1.0
        denom = eq.productivity * eq.utilization * hours
        ks = telescoped(k_series("yard_equipment", "equipment", e_eq, run._price(case, eq.unit_price_key, warn)))
        prev = None
        for i in range(len(phases)):
            yv = m.var(0.0, cost=ks[i], integer=True)
            if prev is not None:
                m.ge({yv: 1.0, prev: -1.0})
            prev = yv
            for y in years_of_phase[i]:
                terms = {yv: 1.0}
                for f in fs:
                    for c, xv in xs_at(f, y):
                        _add(terms, xv, -val(c, "storage.throughput", y) * mult / denom)
                m.ge(terms)
    # ── truk dermaga–lapangan ──
    teu_box = p.container.share_20ft + 2 * (1 - p.container.share_20ft)
    for eq in sp.yard_equipment:
        if eq.role != "transport" or not eq.unit_price_key:
            continue
        term = next((tt for tt in site.terminals if eq.cargo_form in tt.cargo_forms), None)
        speed = eq.params.get("speed_kmh")
        if term is None or not speed or (term.id, 0) not in n_var:
            continue
        t = term.id
        fs = [f for f in active if flows[f].cargo_form == eq.cargo_form]
        if not fs:
            continue
        yard_min = eq.params.get("unload_min")
        if yard_min is None:
            ye = next((q for q in sp.yard_equipment if q.role == "yard" and q.cargo_form == eq.cargo_form), None)
            yard_min = 0.0 if ye is None else 60.0 * eq.productivity * (
                teu_box if eq.productivity_unit.startswith("box") and ye.productivity_unit.upper().startswith("TEU")
                else 1.0) / ye.productivity
        rates = {}
        for e in cs.usable_equipment(t):
            crane = next(q for q in case.equipment if q.id == e)
            rate = crane.productivity.get(eq.cargo_form)
            if rate is not None and eq.productivity_unit.startswith("box") == (rate.unit == "box/h"):
                rates[e] = rate
        if not rates:
            continue
        ks = telescoped(k_series("trucks", "equipment", e_eq, run._price(case, eq.unit_price_key, warn)))
        neqs = {c.key: int(vessel.n_equipment(c.ship, case.equipment_rules, t)) for f in fs for c in cand[f]}
        qv = sorted(set(neqs.values()))
        dq = [q - (qv[i - 1] if i else 0) for i, q in enumerate(qv)]
        sd_max = [sum(max(val(c, "terminal.ship_days", y) for c in cand[f]) for f in fs if active[f][y]) for y in range(n)]
        u_g = max(1, math.ceil(max(sd_max) / p.working_days_per_year - 1e-9))
        u_n = int(m.ub[n_var[(t, 0)]])
        big_a = float(u_n * max(int(vessel.n_equipment(c.ship, case.equipment_rules, t))
                                for f in cs.terminal_flows[t] if f in active for c in cand[f]))
        big_b = float(u_g * qv[-1])
        cr_bar = big_a
        prev = None
        tr_of_phase = []
        for i in range(len(phases)):
            tv = m.var(0.0, cost=ks[i])
            if prev is not None:
                m.ge({tv: 1.0, prev: -1.0})
            prev = tv
            tr_of_phase.append(tv)
        per_cache: dict[tuple[str, float, int], int] = {}
        mu_f: dict[tuple[tuple[str, int], ...], list[int]] = {}

        def per_crane(e: str, dist_m: float, y: int, fs: list[str] = fs, rates: dict = rates, eq=eq, speed: float = speed,
                      yard_min: float = yard_min, per_cache: dict = per_cache) -> int:
            key = (e, dist_m, y)
            if key not in per_cache:
                best = 0
                for f in fs:
                    if active[f][y]:
                        rt = rates[e].unload if flows[f].direction == "inbound" else rates[e].load
                        best = max(best, storage.trucks_per_crane(*storage.truck_cycle(
                            eq.productivity, rt, dist_m / 1000.0, speed, yard_min)))
                per_cache[key] = best
            return per_cache[key]

        for y in range(n):
            act = [f for f in fs if active[f][y]]
            if not act:
                continue
            gv = m.var(0, u_g, integer=True)
            terms = {gv: p.working_days_per_year}
            for f in act:
                for c, xv in xs_at(f, y):
                    _add(terms, xv, -val(c, "terminal.ship_days", y))
            m.ge(terms)
            sig = tuple((f, group_y[y]) for f in act)  # μF sama untuk tahun dengan flow aktif & grup sama
            if sig not in mu_f:
                mus = [m.var(0.0, 1.0) for _ in qv]
                for qi in range(len(qv) - 1):
                    m.ge({mus[qi]: 1.0, mus[qi + 1]: -1.0})
                for f, g in sig:
                    for c in cand[f]:
                        m.ge({mus[qv.index(neqs[c.key])]: 1.0, x[(f, g, c.key)]: -1.0})
                mu_f[sig] = mus
            b_expr: dict[int, float] = {}
            for qi, muv in enumerate(mu_f[sig]):
                pb = m.var(0.0)
                m.ge({pb: 1.0, gv: -1.0, muv: -float(u_g)}, -float(u_g))
                b_expr[pb] = float(dq[qi])
            dl = m.binary()
            cr = m.var(0.0)
            terms = {cr: 1.0, dl: big_a}
            for k, v in pi_a[(t, y)].items():
                _add(terms, k, -v)
            m.ge(terms)  # cr ≥ A − Ā·δ
            terms = {cr: 1.0, dl: -big_b}
            for k, v in b_expr.items():
                _add(terms, k, -v)
            m.ge(terms, -big_b)  # cr ≥ B − B̄·(1 − δ)
            for e in rates:
                groups_: dict[int, list[int]] = {}
                for (mo, li), ln in trestle_len[t].items():
                    groups_.setdefault(per_crane(e, ln, y), []).append(lam[(t, mo, li)])
                for per, lams in groups_.items():
                    big_t = per * cr_bar
                    terms = {tr_of_phase[phase_y[y]]: 1.0, cr: -float(per), z[(t, e)]: -big_t}
                    for lv in lams:
                        _add(terms, lv, -big_t)
                    m.ge(terms, -2.0 * big_t)
    notes += sorted(set(warn))
    m.clean()
    return Built(m, x, z, w, n_groups, notes)


# ─── pemecahan ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _selection(cs: CandidateSet, b: Built, sol: list[float], phased: bool) -> Selection:
    ships: dict[str, str] = {}
    by_phase: dict[str, list[str]] = {}
    for f in cs.flows:
        per = []
        for g in range(b.groups):
            key = max((k for k in b.x if k[0] == f and k[1] == g), key=lambda k: sol[b.x[k]])
            per.append(key[2][1])
        ships[f] = per[0]
        if phased and len(set(per)) > 1:
            by_phase[f] = per
    equip = {t: e for (t, e), v in b.z.items() if sol[v] > 0.5}
    mode = max(b.w, key=lambda mo: sol[b.w[mo]])
    return Selection(ships, equip, mode, by_phase)  # type: ignore[arg-type]


def _tie_break(cs: CandidateSet, sel: Selection, ev: Evaluation,
               opts: MilpOptions | None = None) -> tuple[Selection, Evaluation]:
    """Kembalikan pilihan ke plan acuan bila NPV evaluator tidak naik > ε (seri) — hanya di dalam ruang yang diizinkan
    opsi (mode perairan, alat dikunci, kapal dilarang), supaya tie-break tidak melanggar batasan pengguna."""
    base = baseline(cs)
    tol = TIE_EPS
    opts = opts or MilpOptions()

    def allowed(s: Selection) -> bool:
        if s.waterside_mode not in opts.modes:
            return False
        if any(s.equipment_by_terminal.get(t) != e for t, e in opts.fix_equipment.items()):
            return False
        return not any(x in opts.exclude.get(f, ()) for f in s.ship_by_flow
                       for x in (s.ship_by_flow_phase.get(f) or [s.ship_by_flow[f]]))

    def try_(s: Selection) -> bool:
        nonlocal sel, ev
        if not allowed(s):
            return False
        e2 = evaluate(cs, s)
        if e2.feasible and e2.npv <= ev.npv + tol:
            sel, ev = s, e2
            return True
        return False

    if sel.waterside_mode != base.waterside_mode:
        try_(replace(sel, waterside_mode=base.waterside_mode))
    for t, e in base.equipment_by_terminal.items():
        if sel.equipment_by_terminal.get(t) != e:
            try_(replace(sel, equipment_by_terminal={**sel.equipment_by_terminal, t: e}))
    for f, sid in base.ship_by_flow.items():
        if f in sel.ship_by_flow_phase:
            per = list(sel.ship_by_flow_phase[f])
            for i, s in enumerate(per):
                if s != sid:
                    new = per[:i] + [sid] + per[i + 1:]
                    ph = dict(sel.ship_by_flow_phase)
                    if len(set(new)) == 1:
                        ph.pop(f)
                        cand = replace(sel, ship_by_flow={**sel.ship_by_flow, f: sid}, ship_by_flow_phase=ph)
                    else:
                        ph[f] = new
                        cand = replace(sel, ship_by_flow_phase=ph)
                    if try_(cand) and f in sel.ship_by_flow_phase:
                        per = list(sel.ship_by_flow_phase[f])
        elif sel.ship_by_flow.get(f) != sid:
            try_(replace(sel, ship_by_flow={**sel.ship_by_flow, f: sid}))
    return sel, ev


def solve(cs: CandidateSet, opts: MilpOptions | None = None, fix: Selection | None = None) -> MilpResult:
    """Selesaikan MILP; solusi dievaluasi ulang dengan evaluator 9a (= calculate) dan seri dipecahkan ke plan acuan."""
    opts = opts or MilpOptions()
    t0 = time.perf_counter()
    b = build(cs, opts, fix)
    exact = bnb_valid(cs)
    notes = list(b.notes)
    if not exact:
        notes.append("didekati: staging bukan per tahap atau eskalasi melebihi diskonto; MILP memakai staging per tahap, "
                     "solusi dievaluasi ulang pada staging asli")
    h = highspy.Highs()
    h.setOptionValue("output_flag", True)  # log diperlukan agar cbMipLogging terpicu
    h.setOptionValue("log_to_console", False)
    h.setOptionValue("time_limit", float(opts.time_limit))
    h.setOptionValue("mip_rel_gap", float(opts.mip_gap))
    h.setOptionValue("random_seed", 0)
    if opts.threads:
        h.setOptionValue("threads", int(opts.threads))
    h.passModel(b.model.lp())
    trace: list[TracePoint] = []

    def _num(v: float) -> float | None:
        return None if v is None or not math.isfinite(v) else float(v)

    def on_improve(e: highspy.cb.HighsCallbackEvent) -> None:  # type: ignore[name-defined]
        d = e.data_out
        inc, bd = _num(d.objective_function_value), _num(d.mip_dual_bound)
        trace.append(TracePoint(time.perf_counter() - t0, inc * SCALE if inc is not None else None,
                                bd * SCALE if bd is not None else None, _num(d.mip_gap), "improving"))

    def on_log(e: highspy.cb.HighsCallbackEvent) -> None:  # type: ignore[name-defined]
        d = e.data_out
        inc, bd = _num(d.mip_primal_bound), _num(d.mip_dual_bound)
        trace.append(TracePoint(time.perf_counter() - t0, inc * SCALE if inc is not None else None,
                                bd * SCALE if bd is not None else None, _num(d.mip_gap), "log"))

    h.cbMipImprovingSolution.subscribe(on_improve)
    h.cbMipLogging.subscribe(on_log)
    h.run()
    info = h.getInfo()
    status = h.modelStatusToString(h.getModelStatus())
    size = {"cols": len(b.model.lb), "rows": len(b.model.rows), "integers": sum(b.model.integer),
            "candidates": len(b.x)}
    if info.primal_solution_status != 2:  # tidak ada solusi layak
        return MilpResult(None, status, None, _num(info.mip_dual_bound), None, exact, None, None, trace,
                          time.perf_counter() - t0, size, notes)
    sol = list(h.getSolution().col_value)
    obj = info.objective_function_value * SCALE
    bound = _num(info.mip_dual_bound)
    trace.append(TracePoint(time.perf_counter() - t0, obj, bound * SCALE if bound is not None else None,
                            _num(info.mip_gap), "final"))
    sel = _selection(cs, b, sol, opts.phased)
    ev = evaluate(cs, sel)
    milp_npv = ev.npv
    if not ev.feasible:
        notes.append("solusi MILP tidak layak menurut evaluator: " + "; ".join(ev.reasons))
    elif opts.tie_break:
        sel, ev = _tie_break(cs, sel, ev, opts)
    return MilpResult(sel, status, obj, bound * SCALE if bound is not None else None, _num(info.mip_gap), exact, ev,
                      milp_npv, trace, time.perf_counter() - t0, size, notes)


def restrict(cs: CandidateSet, terminals: tuple[str, ...]) -> CandidateSet:
    """Ruang keputusan satu komponen terminal (flow terminal lain dikosongkan)."""
    return replace(cs, terminal_flows={t: (fs if t in terminals else []) for t, fs in cs.terminal_flows.items()})


@dataclass
class ModeResult:
    """`opt.by_mode` — optimum untuk satu mode perairan (Σ optimum komponen, w tetap)."""

    mode: str
    selection: Selection | None
    npv: float | None  # evaluator atas gabungan solusi komponen
    objective: float | None  # Σ objektif MILP komponen
    status: str
    gap: float | None
    seconds: float


def solve_by_mode(cs: CandidateSet, opts: MilpOptions | None = None) -> dict[str, ModeResult]:
    """Optimum per mode perairan: untuk w tetap, komponen terminal (K15: MP, CC) terpisah → satu MILP kecil per
    (mode, komponen), lalu digabung dan dievaluasi ulang."""
    opts = opts or MilpOptions()
    out: dict[str, ModeResult] = {}
    comps = [c for c in components(cs.case) if any(cs.terminal_flows[t] for t in c)]
    for mo in opts.modes:
        t0 = time.perf_counter()
        ships: dict[str, str] = {}
        phase: dict[str, list[str]] = {}
        equip: dict[str, str] = {}
        obj, gap, status = 0.0, 0.0, "Optimal"
        ok = True
        for comp in comps:
            r = solve(restrict(cs, comp), replace(opts, modes=(mo,), tie_break=False))
            if r.selection is None or r.objective is None:
                ok, status = False, r.status
                break
            ships.update({f: s for f, s in r.selection.ship_by_flow.items() if cs.terminal_of(f) in comp})
            phase.update({f: s for f, s in r.selection.ship_by_flow_phase.items() if cs.terminal_of(f) in comp})
            equip.update({t: e for t, e in r.selection.equipment_by_terminal.items() if t in comp})
            obj += r.objective
            gap = max(gap, r.gap or 0.0)
            if r.status != "Optimal":
                status = r.status
        if not ok:
            out[mo] = ModeResult(mo, None, None, None, status, None, time.perf_counter() - t0)
            continue
        sel = Selection(ships, equip, mo, phase)  # type: ignore[arg-type]
        ev = evaluate(cs, sel)
        out[mo] = ModeResult(mo, sel, ev.npv if ev.feasible else None, obj, status, gap, time.perf_counter() - t0)
    return out
