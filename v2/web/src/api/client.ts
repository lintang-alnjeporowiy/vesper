// Klien API FastAPI (Tahap 4). Dev: Vite mem-proxy /api → http://127.0.0.1:8000 (vite.config.ts).
import type { CalcRequest, CalcResult, Case, CaseSummary, CompareRequest, Exercise, ExerciseKey, WizardBuildResult, WizardRows, WizardSchema, WizardSolveResult, CompareResult, OptimizeRequest, OptimizeResult, ReportRequest, ScenarioRequest, ScenarioResponse, SensRequest, SensResponse, Summary, TemplateImport } from './case'

export const API_BASE = '/api'

export class ApiError extends Error {
  readonly status: number
  /** `detail` mentah dari FastAPI (mis. daftar galat per field /cases/validate). */
  readonly detail: unknown
  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } })
  if (!res.ok) {
    let detail = res.statusText
    let raw: unknown
    try {
      const body = (await res.json()) as { detail?: unknown }
      raw = body.detail
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* respons bukan JSON (mis. proxy gagal karena API mati) */
    }
    throw new ApiError(res.status, detail, raw)
  }
  return res
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await send(path, init)).json()) as T
}

export const fetchCases = () => call<CaseSummary[]>('/cases')

/** Tahap 12b: buka kasus dari folder v2/cases (layar 0). */
export const fetchCase = (id: string) => call<Case>(`/cases/${encodeURIComponent(id)}`)

export const postCalculate = (req: CalcRequest, signal?: AbortSignal) =>
  call<CalcResult>('/calculate', { method: 'POST', body: JSON.stringify(req), signal })

export const postCompare = (req: CompareRequest, signal?: AbortSignal) =>
  call<CompareResult>('/compare', { method: 'POST', body: JSON.stringify(req), signal })

/** Tahap 9b: MILP HiGHS (bawaan) atau B&B; plan terpilih dievaluasi ulang dengan calculate(). */
export const postOptimize = (req: OptimizeRequest, signal?: AbortSignal) =>
  call<OptimizeResult>('/optimize', { method: 'POST', body: JSON.stringify(req), signal })

/** Tahap 10: KPI kasus aktif + skenario kasus (override, rencana, optimasi ulang bila diminta). */
export const postScenarios = (req: ScenarioRequest, signal?: AbortSignal) =>
  call<ScenarioResponse>('/scenarios', { method: 'POST', body: JSON.stringify(req), signal })

/** Tahap 11: import JSON divalidasi engine (422: `detail` = daftar galat per field). */
export const postValidateCase = (body: unknown) => call<Case>('/cases/validate', { method: 'POST', body: JSON.stringify(body) })

/** Tahap 11: rangkuman per fase ala sheet Rangkuman. */
export const postReport = (req: ReportRequest, signal?: AbortSignal) =>
  call<Summary>('/report', { method: 'POST', body: JSON.stringify(req), signal })

/** Tahap 11: export Excel (.xlsx) atau jejak perhitungan (CSV) sebagai blob. */
export async function postExport(kind: 'xlsx' | 'trace', req: ReportRequest): Promise<Blob> {
  return (await send(`/export/${kind}`, { method: 'POST', body: JSON.stringify(req) })).blob()
}

const XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

/** Tahap 12a: template Excel standar kosong (tabel kosong; Kasus & Fase dari acuan). */
export async function getTemplate(): Promise<Blob> {
  return (await send('/template')).blob()
}

/** Tahap 12a: kasus kerja → template Excel (bisa diedit lalu di-import lagi). */
export async function postTemplateExport(req: { case: Case; label: string }): Promise<Blob> {
  return (await send('/template/export', { method: 'POST', body: JSON.stringify(req) })).blob()
}

/** Tahap 12a: template terisi → Case (422: `detail` = galat per sheet / baris / kolom). */
export const postTemplateImport = (file: Blob) =>
  call<TemplateImport>('/template/import', { method: 'POST', body: file, headers: { 'Content-Type': XLSX } })

/** Tahap 14b: template + jawaban pertanyaan data kurang → kasus, atau pertanyaan yang tersisa. */
export async function postTemplateResolve(file: Blob, answers: Record<string, unknown>): Promise<TemplateImport> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return call<TemplateImport>('/template/resolve', { method: 'POST', body: JSON.stringify({ file_b64: btoa(bin), answers }) })
}

/** Tahap 10: tornado, rencana skenario basis dikunci. */
export const postSensitivity = (req: SensRequest, signal?: AbortSignal) =>
  call<SensResponse>('/sensitivity', { method: 'POST', body: JSON.stringify(req), signal })

/** Tahap 15: soal latihan kasus contoh (cases/<id>.soal.json); 404 = kasus tanpa soal. */
export const fetchExercise = (id: string) => call<Exercise>(`/cases/${encodeURIComponent(id)}/exercise`)

/** Tahap 15: kunci jawaban satu bagian, dihitung engine dari kasus asli (Bagian B menjalankan optimasi). */
export const fetchExerciseKey = (id: string, part: 'A' | 'B', signal?: AbortSignal) =>
  call<ExerciseKey>(`/cases/${encodeURIComponent(id)}/exercise/key?part=${part}`, { signal })

/** Tahap 16a: skema wizard (kolom sheet inti dari model, Parameter langkah 1, pustaka kapal & alat). */
export const fetchWizardSchema = () => call<WizardSchema>('/wizard/schema')

/** Tahap 16a: isian wizard dari kasus (kasus contoh / kasus aktif). */
export const postWizardRows = (c: Case) => call<WizardRows>('/wizard/rows', { method: 'POST', body: JSON.stringify({ case: c }) })

/** Tahap 16a: isian wizard → kasus (inti yang sama dengan import Excel) atau pertanyaan/galat. */
export const postWizardBuild = (rows: WizardRows, answers: Record<string, unknown>, signal?: AbortSignal) =>
  call<WizardBuildResult>('/wizard/build', { method: 'POST', body: JSON.stringify({ rows, answers }), signal })

/** Tahap 16b: langkah Solve wizard — hitung + optimasi MILP + rangkuman KPI (rencana optimum jadi plans[0]). */
export const postWizardSolve = (c: Case, timeLimit: number, signal?: AbortSignal) =>
  call<WizardSolveResult>('/wizard/solve', { method: 'POST', body: JSON.stringify({ case: c, time_limit: timeLimit }), signal })
