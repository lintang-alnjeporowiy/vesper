"""Tahap 12a — template Excel standar (SPEC §4.11, layar 0 & 11); versi 2 + import bertanya (Tahap 14b).

Round trip K15 (export → import) = hasil calculate() sama; template kosong (Kasus & Fase dari acuan, tabel kosong →
galat per sheet); galat dipetakan ke sheet/baris/kolom; Parameter lanjutan menimpa acuan; selisih bagian non-template
vs acuan ikut ter-export; rute bukan bolak-balik → peringatan; API.
"""

import base64
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tpt_api.app import XLSX, app
from tpt_engine.calc import run
from tpt_engine.domain import Case, load_case
from tpt_engine.template.workbook import (
    FIRST_ROW,
    FLOW,
    KASUS,
    LANJUTAN,
    PETUNJUK,
    TABLES,
    TARIF,
    TCH,
    TEMPLATE_VERSION,
    TUNDA,
    NeedsInput,
    TemplateError,
    read_template,
    write_template,
)

V2 = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def k15() -> Case:
    return load_case(V2 / "cases" / "k15-batam.json")


@pytest.fixture(scope="module")
def filled(k15) -> bytes:
    data, warnings = write_template(k15, k15)
    assert warnings == []
    return data


def edit(data: bytes, fn) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    fn(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def col_of(ws, key: str) -> int:
    return next(c.column for c in ws[1] if c.value == key)


def kasus_row(ws, path: str) -> int:
    return next(r for r in range(FIRST_ROW, ws.max_row + 1) if ws.cell(r, 1).value == path)


def assert_same_results(a: Case, b: Case):
    ra, rb = run.calculate(a), run.calculate(b)
    assert ra.values.keys() == rb.values.keys()
    for var, by in ra.values.items():
        for key, v in by.items():
            assert rb.values[var][key] == pytest.approx(v, rel=1e-12, abs=1e-9), (var, key)


def test_round_trip_k15(k15, filled):
    """export → import: hasil calculate() identik; rute & rencana sama; skenario tidak ikut (pakai JSON)."""
    c2, warnings = read_template(filled, k15)
    assert warnings == []
    assert_same_results(k15, c2)
    assert run.calculate(c2).values["obj.npv"]["total"] == pytest.approx(105.179e12, rel=1e-4)
    def legs(c):
        return {r.id: [(lg.origin, lg.destination, lg.distance_nm, lg.laden) for lg in r.legs] for r in c.routes}

    assert legs(c2) == legs(k15)
    p1, p2 = k15.plans[0], c2.plans[0]
    assert (p2.ship_by_flow, p2.equipment_by_terminal, p2.waterside_mode) == \
           (p1.ship_by_flow, p1.equipment_by_terminal, p1.waterside_mode)
    assert c2.equipment_rules.max_per_berth == k15.equipment_rules.max_per_berth
    assert c2.scenarios == [] and len(c2.assumptions) == len(k15.assumptions)


def test_blank_template(k15):
    data, _ = write_template(k15)
    wb = load_workbook(io.BytesIO(data))
    assert wb[PETUNJUK]["B1"].value == TEMPLATE_VERSION
    assert wb.sheetnames[:2] == [PETUNJUK, KASUS] and {t.sheet for t in TABLES} <= set(wb.sheetnames)
    ws = wb[KASUS]
    assert ws.cell(kasus_row(ws, "params.discount_rate"), 2).value == 0.1
    assert ws.cell(kasus_row(ws, "params.fuels[HSD].price_rp_per_l"), 2).value == 24000
    assert wb["Fase"].cell(FIRST_ROW + 2, 1).value == "panjang" and wb["Kapal"].max_row < FIRST_ROW
    with pytest.raises(TemplateError) as e:
        read_template(data, k15)
    empty = {i.sheet for i in e.value.issues}
    assert {FLOW, "Kapal", "Pelabuhan", "Alat BM"} <= empty and not {"Fase", "Terminal KEK", "Komoditas"} & empty


def test_errors_mapped_to_cells(k15, filled):
    def bad_port(wb):
        ws = wb[FLOW]
        ws.cell(FIRST_ROW + 1, col_of(ws, "port_id"), "nowhere")

    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, bad_port), k15)
    i = e.value.issues[0]
    assert (i.sheet, i.row) == (FLOW, FIRST_ROW + 1) and "nowhere" in i.msg

    def bad_values(wb):
        ws = wb["Kapal"]
        ws.cell(FIRST_ROW + 2, col_of(ws, "loa_m"), -5)
        wk = wb[KASUS]
        wk.cell(kasus_row(wk, "params.bor_max"), 2, 1.7)

    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, bad_values), k15)
    got = {(i.sheet, i.row, i.column) for i in e.value.issues}
    loa = load_workbook(io.BytesIO(filled))["Kapal"]
    assert ("Kapal", FIRST_ROW + 2, loa.cell(1, col_of(loa, "loa_m")).column_letter) in got
    assert any("bor_max" in i.msg for i in e.value.issues)

    def bad_ref(wb):  # integritas lintas sheet (dicek setelah semua field valid)
        ws = wb[FLOW]
        ws.cell(FIRST_ROW, col_of(ws, "kapal_rencana"), "kapal_hantu")

    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, bad_ref), k15)
    assert any(i.sheet == FLOW and "kapal_hantu" in i.msg for i in e.value.issues)

    with pytest.raises(TemplateError, match="bukan template Vesper"):
        read_template(edit(filled, lambda wb: wb[PETUNJUK].cell(1, 2, "lain")), k15)


def test_parameter_lanjutan_overrides(k15, filled):
    """Baris Parameter lanjutan diterapkan terakhir (menimpa Kasus & acuan); discount 12 % → Rp 88,00 T (I9)."""
    def add(wb):
        ws = wb[LANJUTAN]
        ws.cell(FIRST_ROW, 1, "params.discount_rate")
        ws.cell(FIRST_ROW, 2, 0.12)
        ws.cell(FIRST_ROW + 1, 1, "tariffs.classes[utama].labuh_domestic_rp_per_gt")
        ws.cell(FIRST_ROW + 1, 2, 999)

    c2, _ = read_template(edit(filled, add), k15)
    assert c2.params.discount_rate == 0.12
    assert next(t for t in c2.tariffs.classes if t.tariff_class == "utama").labuh_domestic_rp_per_gt == 999
    assert run.calculate(c2).values["obj.npv"]["total"] == pytest.approx(88.00e12, rel=1e-3)


def test_export_diff_and_warnings(k15):
    """Bagian non-template yang berbeda dari acuan → baris Parameter lanjutan (round trip tetap setara); rute bukan
    bolak-balik → peringatan di Petunjuk."""
    d = k15.model_dump()
    d["unit_prices"][0]["price_rp"] *= 2
    case = Case.model_validate(d)
    data, warnings = write_template(k15, case)
    assert warnings == []
    wl = load_workbook(io.BytesIO(data))[LANJUTAN]
    paths = [wl.cell(r, 1).value for r in range(FIRST_ROW, wl.max_row + 1)]
    assert f"unit_prices[{case.unit_prices[0].key}].price_rp" in paths
    c2, _ = read_template(data, k15)
    assert c2.unit_prices[0].price_rp == case.unit_prices[0].price_rp
    assert_same_results(case, c2)

    d = k15.model_dump()
    legs = d["routes"][0]["legs"]  # badas → KEK → belawan → badas (segitiga)
    legs[1]["destination"] = "belawan"
    legs.append({**legs[1], "origin": "belawan", "destination": "badas"})
    _, warnings = write_template(k15, Case.model_validate(d))
    assert any("bukan bolak-balik" in w for w in warnings)


def test_api_template(k15, filled):
    client = TestClient(app)
    r = client.get("/api/template")
    assert r.status_code == 200 and r.headers["content-type"].startswith(XLSX)
    assert 'filename="vesper-template_' in r.headers["content-disposition"]
    x = client.post("/api/template/export", json={"case": k15.model_dump(mode="json"), "label": "kasus"})
    assert x.status_code == 200 and 'filename="k15-batam_kasus_template_' in x.headers["content-disposition"]
    imp = client.post("/api/template/import", content=x.content, headers={"Content-Type": XLSX})
    assert imp.status_code == 200, imp.text
    body = imp.json()  # K15: dermaga Lampia kosong → ditanyakan (disarankan, tanpa usulan)
    assert body["case"] is None and [q["id"] for q in body["questions"]] == ["Pelabuhan!longest_berth_m!4"]
    ans = {q["id"]: "" for q in body["questions"]}  # dibiarkan kosong
    res = client.post("/api/template/resolve", json={"file_b64": base64.b64encode(x.content).decode(), "answers": ans})
    assert res.status_code == 200 and res.json()["questions"] == []
    assert_same_results(k15, Case.model_validate(res.json()["case"]))
    junk64 = client.post("/api/template/resolve", json={"file_b64": "%%%", "answers": {}})
    assert junk64.status_code == 422
    bad = client.post("/api/template/import", content=r.content, headers={"Content-Type": XLSX})
    assert bad.status_code == 422
    assert {"sheet", "row", "column", "msg"} <= set(bad.json()["detail"][0])
    junk = client.post("/api/template/import", content=b"bukan excel", headers={"Content-Type": XLSX})
    assert junk.status_code == 422 and "bukan file Excel" in junk.json()["detail"][0]["msg"]


def test_tch_sheet(k15, filled):
    """Sheet TCH (Tahap 12b): tipe yang muncul menggantikan titik acuan, tipe lain tetap acuan; tipe tak dikenal → galat;
    sheet dihapus (template lama) → acuan."""
    def gc_only(wb):
        ws = wb[TCH]
        for r in range(FIRST_ROW, ws.max_row + 1):
            for c in range(1, 6):
                ws.cell(r, c).value = None
        for i, (size, rate) in enumerate(((5000, 7650), (20000, 15200))):
            ws.cell(FIRST_ROW + i, 1, "general_cargo_ship")
            ws.cell(FIRST_ROW + i, 3, size)
            ws.cell(FIRST_ROW + i, 4, rate)

    c2, _ = read_template(edit(filled, gc_only), k15)
    types = {t.code: t for t in c2.ship_types}
    assert [(p.size, p.usd_per_day) for p in types["general_cargo_ship"].tch_points] == [(5000, 7650), (20000, 15200)]
    assert types["tanker"].tch_points == next(t for t in k15.ship_types if t.code == "tanker").tch_points
    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, lambda wb: wb[TCH].cell(FIRST_ROW, 1, "kapal_hantu")), k15)
    assert any(i.sheet == TCH and "kapal_hantu" in i.msg for i in e.value.issues)
    c3, _ = read_template(edit(filled, lambda wb: wb.remove(wb[TCH])), k15)
    assert_same_results(k15, c3)


def test_tariff_sheets(k15, filled):
    """Sheet Tarif & Tarif tunda (Tahap 12c): berisi baris → seluruh buku tarif diganti (kode kelas bebas, mis. per
    pelabuhan); rentang GT tunda tidak lengkap → galat; sheet dihapus (template lama) → acuan."""
    def one_port_class(wb):
        ws, wt = wb[TARIF], wb[TUNDA]
        for r in range(FIRST_ROW + 1, ws.max_row + 1):  # sisakan kelas pertama, ganti kodenya
            for c in range(1, ws.max_column + 1):
                ws.cell(r, c).value = None
        code = ws.cell(FIRST_ROW, 1).value
        ws.cell(FIRST_ROW, 1, "pel.contoh")
        ws.cell(FIRST_ROW, 2, 999.0)
        for r in range(FIRST_ROW, wt.max_row + 1):
            if wt.cell(r, 1).value == code:
                wt.cell(r, 1, "pel.contoh")
            else:
                for c in range(1, wt.max_column + 1):
                    wt.cell(r, c).value = None
        wp = wb["Pelabuhan"]
        col = next(c.column for c in wp[1] if c.value == "tariff_class")
        for r in range(FIRST_ROW, wp.max_row + 1):
            if wp.cell(r, 1).value:
                wp.cell(r, col, "pel.contoh")

    c2, _ = read_template(edit(filled, one_port_class), k15)
    assert [t.tariff_class for t in c2.tariffs.classes] == ["pel.contoh"]
    assert c2.tariffs.classes[0].labuh_domestic_rp_per_gt == 999.0
    assert [(b.gt_min, b.gt_max) for b in c2.tariffs.tug_gt_bands] == [(b.gt_min, b.gt_max) for b in k15.tariffs.tug_gt_bands]
    assert {p.tariff_class for p in c2.ports} == {"pel.contoh"}
    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, lambda wb: wb[TUNDA].delete_rows(FIRST_ROW, 1)), k15)
    assert any(i.sheet == TUNDA and "rentang GT" in i.msg for i in e.value.issues)
    c3, _ = read_template(edit(filled, lambda wb: (wb.remove(wb[TARIF]), wb.remove(wb[TUNDA]))), k15)
    assert c3.tariffs == k15.tariffs


def test_questions_wajib_and_disarankan(k15, filled):
    """Sel kosong ditanyakan (Tahap 14b): wajib (draft kapal) tanpa nilai bawaan, disarankan dengan usulan (massa jenis
    dari acuan) atau pilihan (kapal rencana). Dijawab → kasus; tanpa ask → wajib = galat, disarankan = usulan."""
    in_sheet = {r[0] for r in load_workbook(io.BytesIO(filled))["Komoditas"].iter_rows(min_row=FIRST_ROW,
                                                                                         values_only=True) if r[0]}
    coms = {c.id: c for c in k15.commodities}
    fi = next(i for i, f in enumerate(k15.flows) if f.unit == "ton" and f.cargo_form in ("CC", "CK", "GC")
              and f.commodity_id not in in_sheet and coms[f.commodity_id].density_t_m3)
    row = FIRST_ROW + fi

    def holes(wb):
        k, f = wb["Kapal"], wb[FLOW]
        k.cell(FIRST_ROW, col_of(k, "draft_m")).value = None
        f.cell(row, col_of(f, "commodity.density_t_m3")).value = None
        f.cell(row, col_of(f, "commodity.stowage_factor_m3_t")).value = None  # SF juga menggantikan massa jenis
        f.cell(row, col_of(f, "kapal_rencana")).value = None

    data = edit(filled, holes)
    with pytest.raises(NeedsInput) as e:
        read_template(data, k15, ask=True)
    qs = {q.id: q for q in e.value.questions}
    ship_id, flow_id = k15.ships[0].id, k15.flows[fi].id
    q_draft, q_rho, q_ship = (qs[f"Kapal!draft_m!{FIRST_ROW}"], qs[f"{FLOW}!commodity.density_t_m3!{row}"],
                              qs[f"{FLOW}!kapal_rencana!{row}"])
    assert q_draft.level == "wajib" and q_draft.kind == "num" and q_draft.unit == "m" and ship_id in q_draft.label
    com = coms[k15.flows[fi].commodity_id]
    assert q_rho.level == "disarankan" and q_rho.suggested == com.density_t_m3
    plan_ship = k15.plans[0].ship_by_flow[flow_id]
    assert q_ship.level == "disarankan" and q_ship.choices and plan_ship in q_ship.choices

    ans = {q.id: "" for q in e.value.questions} | {q_draft.id: k15.ships[0].draft_m, q_rho.id: q_rho.suggested,
                                                       q_ship.id: plan_ship}
    c2, _ = read_template(data, k15, answers=ans, ask=True)
    assert_same_results(k15, c2)

    with pytest.raises(TemplateError) as e2:
        read_template(data, k15)
    assert any(i.sheet == "Kapal" and i.row == FIRST_ROW and "draft_m" in i.msg for i in e2.value.issues)
    c3, w3 = read_template(data, k15, answers={q_draft.id: k15.ships[0].draft_m})
    assert any("massa jenis" in w for w in w3)
    assert next(c for c in c3.commodities if c.id == com.id).density_t_m3 == com.density_t_m3

    assert flow_id not in c3.plans[0].ship_by_flow  # tanpa usulan → dibiarkan kosong


def test_tenant_and_commodity_from_names(k15, filled):
    """Id tenant & komoditas boleh kosong: dibentuk dari nama; nama berbeda untuk id sama → galat."""
    def no_ids(wb):
        f = wb[FLOW]
        for key in ("tenant_id", "commodity_id"):
            for r in range(FIRST_ROW, f.max_row + 1):
                f.cell(r, col_of(f, key)).value = None

    c2, _ = read_template(edit(filled, no_ids), k15)
    assert {t.name for t in c2.tenants} == {t.name for t in k15.tenants}
    assert all(t.id == t.name.strip().lower().replace(" ", "_").replace(".", "") or t.id for t in c2.tenants)
    assert len(c2.commodities) == len(k15.commodities)

    def clash(wb):
        f = wb[FLOW]
        r2 = next(r for r in range(FIRST_ROW + 1, f.max_row + 1)
                  if f.cell(r, col_of(f, "tenant_id")).value == f.cell(FIRST_ROW, col_of(f, "tenant_id")).value)
        f.cell(r2, col_of(f, "tenant.name"), "Nama Lain")

    with pytest.raises(TemplateError) as e:
        read_template(edit(filled, clash), k15)
    assert any(i.sheet == FLOW and "berbeda" in i.msg for i in e.value.issues)


def test_optional_sheets_use_acuan(k15, filled):
    """Terminal KEK, Batimetri, Fase dihapus → acuan; alat rencana acuan yang tidak ada di Alat BM → ditanyakan."""
    c2, _ = read_template(edit(filled, lambda wb: [wb.remove(wb[n]) for n in ("Terminal KEK", "Batimetri", "Fase")]),
                          k15)
    assert_same_results(k15, c2)

    def rename_eq(wb):
        for n in ("Terminal KEK", "Batimetri", "Fase"):
            wb.remove(wb[n])
        a = wb["Alat BM"]
        for r in range(FIRST_ROW, a.max_row + 1):
            if a.cell(r, 1).value:
                a.cell(r, 1, f"x.{a.cell(r, 1).value}")

    data = edit(filled, rename_eq)
    with pytest.raises(NeedsInput) as e:
        read_template(data, k15, ask=True)
    alat = [q for q in e.value.questions if q.id.startswith("plan!alat!")]
    assert {q.id.split("!")[2] for q in alat} == set(k15.plans[0].equipment_by_terminal)
    ans = {q.id: "" for q in e.value.questions} | {
        q.id: f"x.{k15.plans[0].equipment_by_terminal[q.id.split('!')[2]]}" for q in alat}
    c3, _ = read_template(data, k15, answers=ans, ask=True)
    assert c3.plans[0].equipment_by_terminal == {t: f"x.{e}" for t, e in k15.plans[0].equipment_by_terminal.items()}


def test_old_template_version_rejected(k15, filled):
    with pytest.raises(TemplateError, match="versi lama"):
        read_template(edit(filled, lambda wb: wb[PETUNJUK].cell(1, 2, "vesper-template-1")), k15)
