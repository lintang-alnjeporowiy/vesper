"""FastAPI Vesper (TPT Planner v2) — daftar kasus, kalkulasi per modul (demand, voyage), bandingkan kandidat kapal,
inti voyage satu kapal × satu rute × satu muatan (`/api/voyage`, Tahap 14c).

Semua rute di bawah `/api` (dev: Vite mem-proxy `/api` → :8000). Tahap 13a: FastAPI juga menyajikan build web
`web/dist` di `/` (satu port, `tools/run.ps1`; env `TPT_WEB_DIST`).
Skema OpenAPI → `web/src/api/openapi.ts` lewat `tools/export_openapi.py` + `npm run gen:api`.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from tpt_api.multi import account as multi_account
from tpt_api.multi import auth as multi_auth
from tpt_api.multi import jobs as multi_jobs
from tpt_api.multi import workspace as multi_ws
from tpt_api.multi.config import settings as multi_settings
from tpt_api.multi.security import SecurityMiddleware
from tpt_engine.calc.core import VoyageResult, VoyageSpec, run_voyage
from tpt_engine.calc.run import MODULES, CalcResult, CompareResult, Module, calculate, compare
from tpt_engine.calc.shipcost import CostError
from tpt_engine.calc.voyage import VoyageError
from tpt_engine.domain import Case, load_case
from tpt_engine.exercise import Exercise, ExerciseKey, Part, answer_key, exercise_path, load_exercise
from tpt_engine.optimizer.service import OptimizeOptions, OptimizeRequest, OptimizeResult, optimize_case
from tpt_engine.report.summary import Summary, build_summary
from tpt_engine.report.trace import to_csv, trace_rows
from tpt_engine.report.xlsx import workbook
from tpt_engine.scenario.compare import ScenarioRequest, ScenarioResponse, evaluate_scenarios
from tpt_engine.scenario.sensitivity import SensRequest, SensResponse, sensitivity
from tpt_engine.template.wizard import WizardBuildResult, WizardRows, WizardSchema, WizardSolveResult, case_rows
from tpt_engine.template.wizard import build as wizard_build
from tpt_engine.template.wizard import schema as wizard_schema
from tpt_engine.template.wizard import solve as wizard_solve
from tpt_engine.template.workbook import (
    NeedsInput,
    TemplateError,
    TemplateIssue,
    TemplateQuestion,
    read_template,
    write_template,
)

CASES_DIR = Path(os.environ.get("TPT_CASES_DIR") or Path(__file__).resolve().parents[3] / "cases")
#: kasus acuan template Excel (bagian yang tidak ada di template: tarif, TCH, aturan alat, penyimpanan, harga satuan)
ACUAN = Path(os.environ.get("TPT_TEMPLATE_BASE") or CASES_DIR / "k15-batam.json")

#: Tahap 18a: VESPER_DOCS=0 mematikan /docs, /redoc, /openapi.json (server publik); bawaan hidup (dev & lokal)
DOCS = os.environ.get("VESPER_DOCS", "1").strip().lower() not in ("0", "false", "tidak", "no")
app = FastAPI(
    title="Vesper API",
    version="0.9.0",
    description="Engine perencanaan transportasi laut (TPT). Hasil /calculate berkunci id variabel registry.",
    separate_input_output_schemas=False,
    docs_url="/docs" if DOCS else None,
    redoc_url="/redoc" if DOCS else None,
    openapi_url="/openapi.json" if DOCS else None,
)
# Tahap 17a: lapisan multi-user (aktif bila VESPER_MODE=multi; mode lokal tidak berubah)
app.middleware("http")(multi_auth.guard)
# Tahap 17c: batas ukuran isi & laju, header keamanan, galat 500 generik (terluar, membungkus guard)
app.add_middleware(SecurityMiddleware)
app.include_router(multi_auth.router)
app.include_router(multi_account.router)
app.include_router(multi_auth.admin_router)
app.include_router(multi_ws.router)
app.include_router(multi_jobs.router)
multi_ws.configure(CASES_DIR)
multi_jobs.configure(CASES_DIR)


def _no_sync(kind: str) -> None:
    """Tahap 17b: di mode multi hitung berat wajib lewat antrean (`POST /api/jobs`), tidak bisa dilewati."""
    if multi_settings().multi:
        raise HTTPException(409, f"mode multi: hitung berat lewat antrean — POST /api/jobs dengan kind '{kind}'")


class CaseSummary(BaseModel):
    id: str = Field(description="nama file tanpa .json")
    name: str
    location: str | None = None
    status: Literal["siap", "tidak_valid"]
    error: str | None = None
    has_exercise: bool = Field(False, description="Tahap 15: ada soal latihan (cases/<id>.soal.json)")


class CalcRequest(BaseModel):
    case: Case = Field(description="kasus aktif (termasuk editan di UI)")
    modules: list[Module] = Field(list(MODULES), description="modul engine yang dihitung (dependensi ikut)")
    plan_id: str | None = Field(None, description="rencana kapal & alat; default plan pertama kasus")
    ship_by_flow: dict[str, str] | None = Field(None, description="override kapal per flow di atas plan")
    equipment_by_terminal: dict[str, str] | None = Field(None, description="override alat per terminal KEK di atas plan")
    ship_by_flow_phase: dict[str, list[str]] | None = Field(
        None, description="override kapal per tahap horizon.phases per flow (opsi ganti kapal per fase)")


class CompareRequest(BaseModel):
    case: Case = Field(description="kasus aktif (termasuk editan di UI)")
    flow_id: str
    plan_id: str | None = None
    ship_by_flow: dict[str, str] | None = None
    equipment_by_terminal: dict[str, str] | None = None


class VoyageRequest(BaseModel):
    voyage: VoyageSpec = Field(description="satu kapal × satu rute × satu muatan (inti voyage, Tahap 14c)")
    base_case: str | None = Field(
        None, description="id kasus tersimpan (mis. k15-batam) untuk melengkapi yang kosong: params, tariffs, "
                          "ship_type (dari kode tipe kapal), allowed_ship_types (matriks kompatibilitas)")


class WizardBuild(BaseModel):
    rows: WizardRows = Field(description="isian wizard: baris per sheet template, Parameter, Parameter lanjutan")
    answers: dict[str, Any] = Field({}, description="jawaban pertanyaan non-sel (mis. plan!alat!<terminal>)")


class WizardPrefill(BaseModel):
    case: Case = Field(description="kasus yang dijadikan isian awal wizard (kasus contoh / kasus aktif)")


class WizardSolve(BaseModel):
    case: Case = Field(description="kasus hasil /wizard/build (plans[0] = rencana isian)")
    time_limit: float = Field(60.0, gt=0, le=300, description="batas waktu MILP, s (VPS 1 vCPU: 60 s cukup untuk K15)")


class ReportRequest(BaseModel):
    case: Case = Field(description="kasus kerja (plans[0] = rencana manual UI); dihitung ulang dengan calculate()")
    scenarios: ScenarioResponse | None = Field(None, description="hasil /scenarios terakhir layar 11 (lembar Skenario)")
    sensitivity: SensResponse | None = Field(None, description="hasil /sensitivity terakhir layar 11 (tornado)")
    label: str = Field("kasus", description="bagian nama file: 'kasus' atau id skenario yang dimuat")


class TemplateExport(BaseModel):
    case: Case = Field(description="kasus kerja (plans[0] = rencana manual UI)")
    label: str = Field("kasus", description="bagian nama file: 'kasus' atau id skenario yang dimuat")


class TemplateImport(BaseModel):
    case: Case | None = Field(None, description="kasus tervalidasi; None bila masih ada pertanyaan")
    questions: list[TemplateQuestion] = Field(
        [], description="Tahap 14b: data yang perlu dilengkapi (wajib / disarankan); jawab lewat /template/resolve")
    warnings: list[str] = []


class TemplateResolve(BaseModel):
    file_b64: str = Field(description="isi file template .xlsx (base64)")
    answers: dict[str, Any] = Field({}, description="id pertanyaan → jawaban (nilai sel / pilihan)")


class TemplateInvalid(BaseModel):
    detail: list[TemplateIssue]


class FieldError(BaseModel):
    loc: list[str | int] = Field(description="jalur field di file kasus")
    msg: str


class CaseInvalid(BaseModel):
    detail: list[FieldError]


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _filename(case: Case, label: str, ext: str) -> str:
    """`<meta.id>_<skenario|kasus>_<YYYY-MM-DD>.<ext>` (karakter aman saja)."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{case.meta.id}_{label or 'kasus'}").strip("-")
    return f"{safe}_{date.today().isoformat()}.{ext}"


def _calc_all(case: Case) -> CalcResult:
    try:
        return calculate(case, list(MODULES))
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    modules: list[str]
    mode: Literal["local", "multi"] = Field("local", description="Tahap 17a: local = satu pengguna tanpa login; "
                                                                 "multi = akun, sesi, ruang kerja (VESPER_MODE)")


def _case_files() -> list[Path]:
    return sorted(p for p in CASES_DIR.glob("*.json") if not p.name.endswith((".schema.json", ".soal.json")))


@app.get("/api/health", response_model=Health, tags=["meta"])
def health() -> Health:
    return Health(version=app.version, modules=list(MODULES), mode=multi_settings().mode)


@app.get("/api/cases", response_model=list[CaseSummary], tags=["cases"])
def list_cases() -> list[CaseSummary]:
    out: list[CaseSummary] = []
    for p in _case_files():
        try:
            c = load_case(p)
            out.append(CaseSummary(id=p.stem, name=c.meta.name, location=c.meta.location, status="siap",
                                   has_exercise=exercise_path(CASES_DIR, p.stem).is_file()))
        except (ValidationError, ValueError) as e:
            out.append(CaseSummary(id=p.stem, name=p.stem, status="tidak_valid", error=str(e).splitlines()[0]))
    return out


@app.get("/api/cases/{case_id}", response_model=Case, tags=["cases"])
def get_case(case_id: str) -> Case:
    p = CASES_DIR / f"{case_id}.json"
    if "/" in case_id or "\\" in case_id or not p.is_file():
        raise HTTPException(404, f"kasus '{case_id}' tidak ditemukan")
    return load_case(p)


def _exercise(case_id: str) -> Exercise:
    get_case(case_id)  # 404 bila kasus tidak ada
    p = exercise_path(CASES_DIR, case_id)
    if not p.is_file():
        raise HTTPException(404, f"kasus '{case_id}' belum punya soal latihan")
    return load_exercise(p)


@app.get("/api/cases/{case_id}/exercise", response_model=Exercise, tags=["cases"])
def get_exercise(case_id: str) -> Exercise:
    """Soal latihan kasus contoh (Tahap 15): teks penugasan, data yang diberikan, pertanyaan Bagian A/B (tanpa kunci)."""
    return _exercise(case_id)


@app.get("/api/cases/{case_id}/exercise/key", response_model=ExerciseKey, tags=["cases"])
def get_exercise_key(case_id: str, part: Part = "A") -> ExerciseKey:
    """Kunci jawaban satu bagian, dihitung engine dari kasus asli (bukan editan UI). Bagian B menjalankan optimasi
    MILP & skenario (K15 ±10 s)."""
    if part == "B":
        _no_sync("exercise_key")
    ex = _exercise(case_id)
    try:
        return answer_key(ex, get_case(case_id), part)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/cases/validate", response_model=Case, tags=["cases"],
          responses={422: {"model": CaseInvalid, "description": "file kasus tidak valid: galat per field"}})
def validate_case(body: Annotated[dict[str, Any], Body(description="isi file kasus JSON")]) -> Case:
    """Import JSON (layar 0): validasi penuh skema & integritas Case; galat dikembalikan per field."""
    try:
        return Case.model_validate(body)
    except ValidationError as e:
        errs = [FieldError(loc=[str(x) if not isinstance(x, int) else x for x in er["loc"]], msg=er["msg"])
                for er in e.errors(include_url=False, include_input=False)]
        raise HTTPException(422, [x.model_dump() for x in errs]) from e


def _acuan() -> Case:
    return load_case(ACUAN)


def _xlsx(data: bytes, name: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/template", tags=["template"], response_class=Response,
         responses={200: {"content": {XLSX: {}}, "description": "template Excel kosong"}})
def get_template() -> Response:
    """Template Excel standar kosong (tabel kosong; sheet Kasus & Fase berisi nilai acuan K15)."""
    data, _ = write_template(_acuan())
    return _xlsx(data, f"vesper-template_{date.today().isoformat()}.xlsx")


@app.post("/api/template/export", tags=["template"], response_class=Response,
          responses={200: {"content": {XLSX: {}}, "description": "kasus kerja dalam template Excel"}})
def post_template_export(req: TemplateExport) -> Response:
    """Kasus kerja → template Excel (bisa diedit lalu di-import lagi); bagian yang berbeda dari acuan masuk sheet
    'Parameter lanjutan', yang tidak terwakili dicatat di sheet Petunjuk."""
    data, _ = write_template(_acuan(), req.case)
    return _xlsx(data, _filename(req.case, f"{req.label}_template", "xlsx"))


@app.post("/api/template/import", response_model=TemplateImport, tags=["template"],
          openapi_extra={"requestBody": {"required": True, "content": {XLSX: {"schema": {"type": "string",
                                                                                         "format": "binary"}}}}},
          responses={422: {"model": TemplateInvalid, "description": "galat per sheet / baris / kolom"}})
async def post_template_import(request: Request) -> TemplateImport:
    """Template Excel terisi (isi file sebagai body) → Case tervalidasi, atau daftar pertanyaan data kurang."""
    return _import(await request.body(), {})


@app.post("/api/template/resolve", response_model=TemplateImport, tags=["template"],
          responses={422: {"model": TemplateInvalid, "description": "galat per sheet / baris / kolom"}})
def post_template_resolve(req: TemplateResolve) -> TemplateImport:
    """Template + jawaban pertanyaan (Tahap 14b) → Case, atau pertanyaan yang masih tersisa."""
    try:
        data = base64.b64decode(req.file_b64, validate=True)
    except (ValueError, binascii.Error) as e:
        raise HTTPException(422, [TemplateIssue(sheet="-", msg=f"file_b64 bukan base64: {e}").model_dump()]) from e
    return _import(data, req.answers)


def _import(data: bytes, answers: dict[str, Any]) -> TemplateImport:
    try:
        case, warnings = read_template(data, _acuan(), answers=answers, ask=True)
    except NeedsInput as q:
        return TemplateImport(questions=q.questions, warnings=q.warnings)
    except TemplateError as e:
        raise HTTPException(422, [i.model_dump() for i in e.issues]) from e
    return TemplateImport(case=case, warnings=warnings)


_SCHEMA_CACHE: dict[tuple, WizardSchema] = {}


@app.get("/api/wizard/schema", response_model=WizardSchema, tags=["wizard"])
def get_wizard_schema() -> WizardSchema:
    """Tahap 16a: kolom per sheet inti (dari model, sama dengan template), Parameter langkah 1 + nilai acuan,
    terminal acuan, pustaka kapal & alat gabungan kasus contoh (`cases/*.json`)."""
    files = _case_files()
    key = tuple((p.name, p.stat().st_mtime) for p in [ACUAN, *files])
    if key not in _SCHEMA_CACHE:
        lib: dict[str, Case] = {}
        for p in files:
            try:
                lib[p.stem] = load_case(p)
            except (ValidationError, ValueError):
                continue
        _SCHEMA_CACHE.clear()
        _SCHEMA_CACHE[key] = wizard_schema(_acuan(), lib)
    return _SCHEMA_CACHE[key]


@app.post("/api/wizard/rows", response_model=WizardRows, tags=["wizard"])
def post_wizard_rows(req: WizardPrefill) -> WizardRows:
    """Isian wizard dari kasus (prefill kasus contoh / tombol Wizard dengan kasus aktif) — penulis template yang sama."""
    return case_rows(req.case, _acuan())


@app.post("/api/wizard/build", response_model=WizardBuildResult, tags=["wizard"])
def post_wizard_build(req: WizardBuild) -> WizardBuildResult:
    """Isian wizard → kasus lewat inti `read_book` (sama dengan import Excel); bila belum lengkap: pertanyaan
    (wajib/disarankan, id `Sheet!kolom!baris`) dan galat per sheet/baris/kolom — dikembalikan 200, bukan 422."""
    return wizard_build(req.rows, _acuan(), req.answers)


@app.post("/api/wizard/solve", response_model=WizardSolveResult, tags=["wizard"])
def post_wizard_solve(req: WizardSolve) -> WizardSolveResult:
    """Mode multi: lewat antrean (kind 'solve'). Tahap 16b: langkah Solve — hitung rencana isian, optimasi MILP (opsi bawaan tanpa per mode & penjelasan), hitung
    ulang rencana optimum; rangkuman KPI dari engine. Kasus hasil memuat rencana optimum sebagai plans[0]."""
    _no_sync("solve")
    try:
        return wizard_solve(req.case, req.time_limit)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/calculate", response_model=CalcResult, tags=["calc"])
def post_calculate(req: CalcRequest) -> CalcResult:
    try:
        return calculate(req.case, list(req.modules), plan_id=req.plan_id, ship_by_flow=req.ship_by_flow,
                         equipment_by_terminal=req.equipment_by_terminal, ship_by_flow_phase=req.ship_by_flow_phase)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/compare", response_model=CompareResult, tags=["calc"])
def post_compare(req: CompareRequest) -> CompareResult:
    """Semua kapal kandidat untuk satu flow: kelayakan + alasan gugur + rantai §5.1–5.3 (layar 4 & 6)."""
    try:
        return compare(req.case, req.flow_id, plan_id=req.plan_id, ship_by_flow=req.ship_by_flow,
                       equipment_by_terminal=req.equipment_by_terminal)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/voyage", response_model=VoyageResult, tags=["calc"])
def post_voyage(req: VoyageRequest) -> VoyageResult:
    """Inti voyage (Tahap 14c): rantai §5.1–5.4 satu kapal × satu rute × satu muatan tanpa kasus utuh — rumus yang
    sama dengan /calculate. Fondasi aplikasi turunan (mis. freight calculator satu voyage)."""
    spec = req.voyage
    if req.base_case is not None:
        base = get_case(req.base_case)
        fill: dict[str, Any] = {}
        if spec.params is None:
            fill["params"] = base.params
        if spec.tariffs is None:
            fill["tariffs"] = base.tariffs
        if spec.ship_type is None:
            fill["ship_type"] = next((t for t in base.ship_types if t.code == spec.ship.ship_type), None)
        if spec.allowed_ship_types is None and spec.cargo_form in base.compatibility:
            fill["allowed_ship_types"] = base.compatibility[spec.cargo_form]
        spec = spec.model_copy(update=fill)
    try:
        return run_voyage(spec)
    except (VoyageError, CostError, ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/optimize", response_model=OptimizeResult, tags=["optim"])
def post_optimize(req: OptimizeRequest) -> OptimizeResult:
    """Optimasi kapal per flow (atau per fase), alat per terminal, mode perairan: MILP HiGHS (bawaan) atau B&B 9a.
    Plan terpilih dievaluasi ulang dengan calculate(); respons membawa jejak konvergensi dan data penjelasan."""
    _no_sync("optimize")
    try:
        return optimize_case(req.case, req.options or OptimizeOptions())
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/scenarios", response_model=ScenarioResponse, tags=["scenario"])
def post_scenarios(req: ScenarioRequest) -> ScenarioResponse:
    """KPI berdampingan untuk kasus aktif dan skenario kasus (override + rencana, optimasi ulang bila diminta)."""
    _no_sync("scenarios")
    try:
        return evaluate_scenarios(req.case, req.scenario_ids, include_active=req.include_active,
                                  time_limit=req.time_limit)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/report", response_model=Summary, tags=["report"])
def post_report(req: ReportRequest) -> Summary:
    """Rangkuman per fase ala sheet Rangkuman (layar 11, cetak/PDF), dari calculate() lengkap atas kasus kerja."""
    return build_summary(req.case, _calc_all(req.case), scenarios=req.scenarios, sensitivity=req.sensitivity)


@app.post("/api/export/xlsx", tags=["report"], response_class=Response,
          responses={200: {"content": {XLSX: {}}, "description": "workbook .xlsx"}})
def post_export_xlsx(req: ReportRequest) -> Response:
    """Export Excel: Rangkuman, Armada, Biaya, Investasi, Skenario, Asumsi & audit, Jejak (nilai, bukan rumus)."""
    res = _calc_all(req.case)
    s = build_summary(req.case, res, scenarios=req.scenarios, sensitivity=req.sensitivity)
    name = _filename(req.case, req.label, "xlsx")
    return Response(workbook(req.case, res, s), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/export/trace", tags=["report"], response_class=Response,
          responses={200: {"content": {"text/csv": {}}, "description": "jejak perhitungan CSV"}})
def post_export_trace(req: ReportRequest) -> Response:
    """Jejak perhitungan CSV: semua variabel × kunci × tahun dari calculate() + metadata registry."""
    name = _filename(req.case, req.label, "csv")
    return Response(to_csv(trace_rows(_calc_all(req.case))), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/sensitivity", response_model=SensResponse, tags=["scenario"])
def post_sensitivity(req: SensRequest) -> SensResponse:
    """Tornado: KPI di titik bawah & atas tiap parameter, rencana skenario basis dikunci."""
    _no_sync("sensitivity")
    try:
        return sensitivity(req.case, req.scenario_id, req.params, list(req.kpis), time_limit=req.time_limit)
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


# ─── Tahap 13a: build web disajikan FastAPI (satu port, `tools/run.ps1`) ─────────────────────────
#: hasil `npm --prefix web run build`; router UI memakai hash (#/7), jadi cukup berkas statis + index.html
WEB_DIST = Path(os.environ.get("TPT_WEB_DIST") or Path(__file__).resolve().parents[3] / "web" / "dist")

_NO_BUILD = """<!doctype html><html lang="id"><meta charset="utf-8"><title>Vesper</title>
<body style="font-family:system-ui;max-width:40rem;margin:4rem auto;line-height:1.5">
<h1>Vesper API berjalan, build web belum ada</h1>
<p>Jalankan <code>v2/Vesper.cmd</code> atau <code>powershell -File v2/tools/run.ps1</code> (membangun web lalu menyajikannya di sini), atau
<code>npm --prefix v2/web run build</code> lalu muat ulang halaman ini. Dokumentasi API: <a href="/docs">/docs</a>.</p>
</body></html>"""


class WebFiles(StaticFiles):
    """Berkas build web: aset berhash disimpan lama di cache browser, index.html selalu diperiksa ulang."""

    async def get_response(self, path: str, scope: Any) -> Response:
        r = await super().get_response(path, scope)
        hashed = path.replace("\\", "/").startswith("assets/")  # Windows: pemisah path "\\"
        r.headers["Cache-Control"] = "public, max-age=31536000, immutable" if hashed else "no-cache"
        return r


def mount_web(target: FastAPI, dist: Path) -> bool:
    """Pasang build web di `/` (didaftarkan terakhir, jadi `/api`, `/docs`, `/openapi.json` tetap didahulukan).
    Build tidak ada → `/` menampilkan petunjuk (503)."""
    if (dist / "index.html").is_file():
        target.mount("/", WebFiles(directory=dist, html=True), name="web")
        return True

    @target.get("/", include_in_schema=False)
    def no_build() -> HTMLResponse:
        return HTMLResponse(_NO_BUILD, status_code=503)

    return False


WEB_MOUNTED = mount_web(app, WEB_DIST)
