"""Tahap 14a — keandalan engine di luar tiga kasus golden: invarian, kasus tepi, dan uji acak (SPEC §14a / ROADMAP).

Invarian dicek pada K15, K21, K24. Uji acak memakai perturbasi sah (lolos validasi `Case`) dengan seed tetap:
engine boleh menolak dengan galat data (VoyageError, CostError, WatersideError, atau peringatan + `incomplete`),
tetapi tidak boleh crash dengan galat Python biasa, dan tidak boleh menghasilkan angka tak hingga / biaya negatif.
"""

import math
import random
from pathlib import Path

import pytest

from tpt_engine.calc import run
from tpt_engine.calc.shipcost import CostError
from tpt_engine.calc.voyage import VoyageError
from tpt_engine.calc.waterside import WatersideError
from tpt_engine.domain import Case, load_case
from tpt_engine.optimizer.candidates import build_candidates
from tpt_engine.optimizer.milp import MilpOptions, solve
from tpt_engine.optimizer.service import OptimizeOptions, optimize_case

V2 = Path(__file__).resolve().parents[2]
NAMES = ("k15-batam", "k21-gresik", "k24-palu")
DATA_ERRORS = (VoyageError, CostError, WatersideError)
COST_PREFIXES = ("shipcost.", "invest.", "agg.", "obj.")


@pytest.fixture(scope="module")
def cases() -> dict[str, Case]:
    return {n: load_case(V2 / "cases" / f"{n}.json") for n in NAMES}


def npv(c: Case) -> float:
    v = run.calculate(c).values["obj.npv"]["total"]
    assert isinstance(v, float)
    return v


def with_params(c: Case, **kw) -> Case:
    return c.model_copy(update={"params": c.params.model_copy(update=kw)})


def edit(c: Case, fn) -> Case:
    d = c.model_dump(mode="json")
    fn(d)
    return Case.model_validate(d)


# ── invarian ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", NAMES)
def test_cost_inputs_move_npv_the_right_way(cases, name):
    """Harga BBM, kurs, eskalasi pelayaran naik → NPV naik; diskonto naik → NPV turun (biaya semuanya positif)."""
    c = cases[name]
    base = npv(c)
    fuels = [f.model_copy(update={"price_rp_per_l": f.price_rp_per_l * 1.2}) for f in c.params.fuels]
    assert npv(with_params(c, fuels=fuels)) > base
    assert npv(with_params(c, usd_rate=c.params.usd_rate * 1.1)) > base
    assert npv(with_params(c, shipping_escalation=c.params.shipping_escalation + 0.02, escalate_tch=True)) > base
    assert npv(with_params(c, discount_rate=c.params.discount_rate + 0.02)) < base


@pytest.mark.parametrize("name", NAMES)
def test_cost_identities(cases, name):
    """Biaya pelayaran = BBM ME + BBM AE + TCH + pelabuhan, per flow per tahun; tidak ada biaya negatif/tak hingga."""
    r = run.calculate(cases[name])
    v = r.values
    assert not r.incomplete
    for f, total in v["shipcost.total"].items():
        assert isinstance(total, list)
        parts = [v[k][f] for k in ("shipcost.fuel_me", "shipcost.fuel_ae", "shipcost.tch", "shipcost.port")]
        for y, t in enumerate(total):
            assert t == pytest.approx(sum(p[y] for p in parts), rel=1e-12, abs=1e-6), (f, y)  # type: ignore[index]
    assert_sane(r)


@pytest.mark.parametrize("name", NAMES)
def test_bigger_payload_never_more_calls(cases, name):
    """Payload kapal terpilih naik 25 % → frekuensi tiap flow tidak naik (flow ton)."""
    c = cases[name]
    r0 = run.calculate(c, ["voyage"])
    plan_ships = set(r0.ship_by_flow.values())

    def grow(d):
        for s in d["ships"]:
            if s["id"] in plan_ships:
                s["payload_t"] = (s.get("payload_t") or c.params.payload_dwt_ratio * s["dwt_t"]) * 1.25
                s["cargo_capacity_m3"] = None

    r1 = run.calculate(edit(c, grow), ["voyage"])
    for f, unit in r0.units.items():
        if unit == "ton" and f in r0.values["voyage.freq"]:
            assert all(b <= a for a, b in zip(r0.values["voyage.freq"][f], r1.values["voyage.freq"][f], strict=True)), f


@pytest.mark.parametrize("name", NAMES)
def test_flow_order_does_not_matter(cases, name):
    """Urutan flow & kapal di berkas kasus tidak mengubah NPV."""
    c = cases[name]
    rev = edit(c, lambda d: (d["flows"].reverse(), d["ships"].reverse()))
    assert npv(rev) == pytest.approx(npv(c), rel=1e-10)


def test_more_candidates_never_worse(cases):
    """Membuang satu kapal (yang dipakai optimum) dari kandidat tidak pernah memperbaiki optimum MILP."""
    c = cases["k21-gresik"]
    full = solve(build_candidates(c, c.plans[0].id), MilpOptions(mip_gap=0.0, time_limit=60))
    assert full.evaluation is not None and full.selection is not None
    checked = 0
    for drop in dict.fromkeys(full.selection.ship_by_flow.values()):
        ships = {f.id: [s.id for s in c.ships if s.id != drop] for f in c.flows}
        cs = build_candidates(c, c.plans[0].id, ships=ships)
        if any(not cs.ships(f.id) for f in c.flows):
            continue  # kapal satu-satunya yang layak untuk suatu flow → pasti tidak layak (juga "tidak lebih baik")
        less = solve(cs, MilpOptions(mip_gap=0.0, time_limit=60))
        assert less.evaluation is not None, drop
        assert less.evaluation.npv >= full.evaluation.npv * (1 - 1e-9), drop
        checked += 1
    assert checked >= 1


# ── kasus tepi ──────────────────────────────────────────────────────────────────────────────────
def test_plan_hole_is_flagged_incomplete(cases):
    """Flow tanpa kapal terpilih: rantai lain tetap dihitung, flow itu tercatat di `incomplete` (NPV bukan total)."""
    c = cases["k21-gresik"]
    hole = next(iter(c.plans[0].ship_by_flow))
    r = run.calculate(edit(c, lambda d: d["plans"][0]["ship_by_flow"].pop(hole)))
    assert r.incomplete == {hole: "belum ada kapal terpilih"}
    assert hole not in r.values["shipcost.total"] and r.values["obj.npv"]["total"] > 0


def test_unworkable_ships_flag_every_flow(cases):
    """Kapal terlalu lambat (RTD > hari operasi): tidak ada NPV 'gratis' diam-diam — semua flow tercatat tidak
    lengkap dengan pesan yang menyebut flow & kapal."""
    c = edit(cases["k21-gresik"], lambda d: [s.update(speed_kn=0.05, ballast_speed_kn=None) for s in d["ships"]])
    r = run.calculate(c)
    assert set(r.incomplete) == {f.id for f in c.flows}
    assert all("RTD melebihi hari operasi" in why and "kapal" in why for why in r.incomplete.values())
    assert all(w.split(":")[0] in r.incomplete for w in r.warnings if "RTD" in w)


def test_no_feasible_ship_is_explained(cases):
    """Semua pelabuhan dangkal: calculate tetap jalan (alasan gugur per flow); optimasi tidak layak dan menyebut
    flow-flow tanpa kapal layak."""
    c = edit(cases["k21-gresik"], lambda d: [p.update(max_draft_m=1.0) for p in d["ports"]])
    r = run.calculate(c)
    assert set(r.reasons) == {f.id for f in c.flows}
    out = optimize_case(c, OptimizeOptions(time_limit=20, per_mode=False, explain=False))
    assert out.status != "Optimal" and out.npv is None
    assert sum("tidak ada kapal layak" in n for n in out.notes) == len(c.flows)


def test_near_zero_demand(cases):
    """Demand mendekati nol (F = 0 di semua tahun untuk flow ton): calculate & MILP tetap jalan (regresi bug
    `min()` pada flow tanpa pelayaran, Tahap 14a)."""
    def tiny(d):
        for f in d["flows"]:
            if f["volume"]["mode"] == "independent":
                f["volume"]["initial"] = f["volume"]["maximum"] = 1e-6

    for name in NAMES:
        c = edit(cases[name], tiny)
        r = run.calculate(c)
        assert_sane(r)
        res = solve(build_candidates(c, c.plans[0].id), MilpOptions(time_limit=30))
        assert res.status == "Optimal", name


@pytest.mark.parametrize("name", NAMES)
def test_escalation_and_incremental_staging(cases, name):
    """Eskalasi harga aktif + staging saat dibutuhkan: calculate & optimizer (didekati) tetap jalan."""
    def esc(d):
        d["params"].update(apply_escalation=True, shipping_escalation=0.02, escalate_tch=True)
        for p in d["plans"]:
            p["staging"] = "incremental"

    c = edit(cases[name], esc)
    assert_sane(run.calculate(c))
    res = solve(build_candidates(c, c.plans[0].id), MilpOptions(time_limit=30))
    assert res.selection is not None and not res.exact


# ── uji acak ────────────────────────────────────────────────────────────────────────────────────
def assert_sane(r: run.CalcResult) -> None:
    for var, by in r.values.items():
        for key, v in by.items():
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, float):
                    assert math.isfinite(x), (var, key)
                    if var.startswith(COST_PREFIXES) and "delta" not in var:
                        assert x >= -1e-6, (var, key, x)


def perturb(c: Case, rng: random.Random) -> Case:
    d = c.model_dump(mode="json")
    for f in d["flows"]:
        v = f["volume"]
        if v["mode"] == "independent":
            k = rng.choice([0.01, 0.3, 1, 3, 20])
            v["initial"] *= k
            if v.get("maximum"):
                v["maximum"] *= k
            v["growth_rate"] = rng.choice([0.0, v["growth_rate"], 0.2])
        else:
            v["ratio"] *= rng.choice([0.1, 1, 5])
    for s in d["ships"]:
        s["speed_kn"] *= rng.choice([0.5, 1, 1.5])
        if rng.random() < 0.2:
            s["payload_t"] = s["dwt_t"] * rng.choice([0.1, 0.95])
    for p in d["ports"]:
        p["productivity"]["value"] *= rng.choice([0.05, 1, 10])
    for fu in d["params"]["fuels"]:
        fu["price_rp_per_l"] *= rng.choice([0.2, 1, 5])
    d["params"]["discount_rate"] = rng.choice([0.0, 0.03, d["params"]["discount_rate"], 0.25])
    d["params"]["bor_max"] = rng.choice([0.3, d["params"]["bor_max"], 0.95])
    same_type: dict[str, list[str]] = {}
    for s in d["ships"]:
        same_type.setdefault(s["ship_type"], []).append(s["id"])
    stype = {s["id"]: s["ship_type"] for s in d["ships"]}
    plan = d["plans"][0]
    for fid, sid in list(plan["ship_by_flow"].items()):
        if rng.random() < 0.5 and sid in stype:
            plan["ship_by_flow"][fid] = rng.choice(same_type[stype[sid]])
    d["scenarios"] = []
    return Case.model_validate(d)


@pytest.mark.parametrize("seed", range(12))
def test_random_perturbations(cases, seed):
    rng = random.Random(1400 + seed)
    c = perturb(cases[NAMES[seed % 3]], rng)
    try:
        r = run.calculate(c)
    except DATA_ERRORS:
        return
    assert_sane(r)
    assert set(r.incomplete) <= {f.id for f in c.flows}
    if seed % 4 == 0:
        res = solve(build_candidates(c, c.plans[0].id), MilpOptions(time_limit=30))
        assert res.status in ("Optimal", "Time limit reached", "Infeasible")
