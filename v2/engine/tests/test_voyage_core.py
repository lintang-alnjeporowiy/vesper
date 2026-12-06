"""Tahap 14c — inti voyage (`calc/core.py`, SPEC §5.10) & `POST /api/voyage`.

DoD: rantai satu kapal × satu rute × satu muatan dari inti voyage identik dengan rantai Vesper untuk semua flow
K15/K21/K24 (semua kapal kompatibel × alat rencana, lewat JSON tervalidasi), contoh tanpa kasus, API + base_case.
"""

import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tpt_api.app import app
from tpt_engine.calc import core, run, shipcost, vessel, voyage
from tpt_engine.domain import Case, load_case

V2 = Path(__file__).resolve().parents[2]
CASES = ("k15-batam", "k21-gresik", "k24-palu")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module", params=CASES)
def case(request) -> Case:
    return load_case(V2 / "cases" / f"{request.param}.json")


def _spec(case: Case, flow_id: str, ship_id: str | None = None) -> core.VoyageSpec:
    """Input inti voyage dari kasus, lewat JSON (validasi penuh seperti dari klien API)."""
    f = next(x for x in case.flows if x.id == flow_id)
    _, ships, equip = run.resolve_plan(case, None, None)
    ship = next(s for s in case.ships if s.id == (ship_id or ships[f.id]))
    unit = run._flow_unit(case, f)
    series = run.demand.project_flows(case)[f.id]
    eid = equip.get(voyage.terminal_of(case, f).id)
    spec = run.voyage_spec(case, f, ship, eid, unit, series)
    return core.VoyageSpec.model_validate_json(spec.model_dump_json())


def test_same_chain_as_vesper_for_every_flow_and_ship(case):
    """Setiap flow × setiap kapal kompatibel (alat rencana): nilai, kelayakan & galat = baris /compare Vesper."""
    n = 0
    for f in case.flows:
        cmp = run.compare(case, f.id)
        for row in cmp.rows:
            if not row.compatible:
                continue
            spec = _spec(case, f.id, row.ship_id)
            if row.error:
                with pytest.raises((voyage.VoyageError, shipcost.CostError)):
                    core.run_voyage(spec)
                continue
            res = core.run_voyage(spec)
            assert res.ship_unit == cmp.unit
            assert (res.feasible, res.reasons, res.notes) == (row.feasible, row.reasons, row.notes)
            assert {k: res.values[k] for k in row.values} == row.values, (f.id, row.ship_id)
            assert set(res.values) - set(row.values) <= {"vessel.teu_cap"}
            n += 1
    assert n >= len(case.flows)


def test_same_as_calculate_incl_port_breakdown(case):
    """Kapal rencana per flow (tanpa ganti kapal per fase): nilai flow & rincian biaya pelabuhan = /calculate."""
    r = run.calculate(case, ["shipcost"])
    for f in case.flows:
        if f.id in r.incomplete or len(set(r.ship_by_flow_phase.get(f.id) or [])) > 1:
            continue
        res = core.run_voyage(_spec(case, f.id, r.ship_by_flow[f.id]))
        for k, v in res.values.items():
            want = r.values[k].get(f.id, r.values[k].get(r.ship_by_flow[f.id]))
            assert v == want, (f.id, k)
        assert res.port_breakdown == r.port_breakdown[f.id]


def test_standalone_voyage_without_case():
    """Freight calculator satu voyage: kapal curah 10.000 DWT, rute pulang-pergi 240 NM, 250.000 t/th — tanpa Case
    (hanya parameter global & buku tarif dari file kasus)."""
    raw = json.loads((V2 / "cases" / "k15-batam.json").read_text(encoding="utf-8"))
    stype = next(t for t in raw["ship_types"] if t["code"] == "bulk_carrier")
    spec = core.VoyageSpec.model_validate({
        "label": "curah",
        "ship": {"id": "bc10", "name": "BC 10k", "ship_type": stype["code"], "dwt_t": 10000, "gt": 6500,
                 "loa_m": 120, "beam_m": 20, "draft_m": 8, "speed_kn": 12, "me_kw": 3500},
        "ship_type": stype,
        "commodity": {"id": "batubara", "name": "Batubara", "cargo_form": "CK", "density_t_m3": 0.8},
        "cargo_form": "CK", "direction": "inbound", "unit": "ton", "ship_unit": "ton",
        "demand": [250000, 0, 400000],
        "route": {"id": "r", "name": "A–KEK", "legs": [
            {"origin": "a", "destination": "KEK", "distance_nm": 120, "laden": True},
            {"origin": "KEK", "destination": "a", "distance_nm": 120, "laden": False}]},
        "ports": [{"id": "a", "name": "Pelabuhan A", "kind": "domestic", "max_draft_m": 10,
                   "productivity": {"mode": "total", "value": 500, "unit": "t/h"}, "tariff_class": "1",
                   "berth_type": "beton"}],
        "home": {"equipment": {"id": "gc", "name": "Grab crane", "kind": "GC", "terminal_id": "x", "price_usd": 1,
                               "productivity": {"CK": {"unload": 400, "load": 400, "unit": "t/h"}}},
                 "n_equipment": 2},
        "params": raw["params"], "tariffs": raw["tariffs"],
    })
    res = core.run_voyage(spec)
    v = res.values
    p = spec.params
    assert p is not None
    pay = p.payload_dwt_ratio * 10000
    assert v["vessel.payload"] == pytest.approx(pay)
    assert v["voyage.freq"] == [math.ceil(250000 / pay), 0.0, math.ceil(400000 / pay)]
    assert v["voyage.t_sea"][0] == pytest.approx(240 / 12 / 24)  # V_ballast = Vs (rasio K15 = 1)
    q = v["voyage.q"][0]
    assert v["voyage.t_port_kek"][0] == pytest.approx(q / (400 * 2) / 24)
    assert v["voyage.t_port_ext"][0] == pytest.approx(q / 500 / 24)
    assert v["shipcost.total"][1] == 0.0 and v["shipcost.total"][0] > 0
    assert v["shipcost.unit"][0] == pytest.approx(v["shipcost.total"][0] / 250000)
    assert res.feasible and res.notes  # panjang dermaga A kosong → catatan
    assert set(res.port_breakdown) == set(core.PORT_PARTS)


def test_standalone_errors():
    k15 = load_case(V2 / "cases" / "k15-batam.json")
    spec = _spec(k15, k15.flows[0].id)
    with pytest.raises(voyage.VoyageError, match="params"):
        core.run_voyage(spec.model_copy(update={"params": None}))
    with pytest.raises(shipcost.CostError, match="tarif"):
        core.run_voyage(spec.model_copy(update={"tariffs": None}))
    with pytest.raises(voyage.VoyageError, match="alat"):
        core.run_voyage(spec.model_copy(update={"home": spec.home.model_copy(update={"equipment": None})}))
    with pytest.raises(voyage.VoyageError, match="tidak ada di daftar pelabuhan"):
        core.run_voyage(spec.model_copy(update={"ports": []}))
    deep = spec.home.model_copy(update={"max_depth_m": 1.0})
    res = core.run_voyage(spec.model_copy(update={"home": deep}))
    assert not res.feasible and any("batas KEK 1 m" in r for r in res.reasons)
    assert vessel.ports_on_route(spec.route, spec.ports) == spec.ports


def test_api_voyage_and_base_case(client):
    k15 = load_case(V2 / "cases" / "k15-batam.json")
    f = k15.flows[0]
    spec = _spec(k15, f.id)
    want = core.run_voyage(spec)
    r = client.post("/api/voyage", json={"voyage": json.loads(spec.model_dump_json())})
    assert r.status_code == 200, r.text
    assert r.json()["values"] == json.loads(want.model_dump_json())["values"]

    bare = json.loads(spec.model_dump_json(exclude={"params", "tariffs", "ship_type", "allowed_ship_types"}))
    miss = client.post("/api/voyage", json={"voyage": bare})
    assert miss.status_code == 422 and "params" in miss.text
    filled = client.post("/api/voyage", json={"voyage": bare, "base_case": "k15-batam"})
    assert filled.status_code == 200, filled.text
    assert filled.json() == r.json()
    assert client.post("/api/voyage", json={"voyage": bare, "base_case": "tidak-ada"}).status_code == 404
