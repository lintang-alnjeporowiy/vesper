// Laporan & export (Tahap 11): rangkuman per fase dari /report, export Excel/CSV dari engine, JSON kasus kerja,
// PDF = cetak browser (tampilan ReportPrint + @media print). Tidak ada perhitungan di web: angka dari engine.
import { useEffect, useState } from 'react'
import type { ReportRequest, Summary, SumRow } from '../api/case'
import { ApiError, postExport, postReport, postTemplateExport } from '../api/client'
import { usePlanner } from '../store'
import { num } from './format'
import type { TraceCtx } from './registry'

const DEBOUNCE_MS = 300
const pad = (n: number) => String(n).padStart(2, '0')

/** Tanggal lokal YYYY-MM-DD. */
export function today(): string {
  const d = new Date()
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** Bagian nama file: id skenario yang dimuat ke kasus aktif, atau "kasus". */
export function exportLabel(): string {
  return usePlanner.getState().activeScenario?.id ?? 'kasus'
}

/** `<meta.id>_<skenario|kasus>_<YYYY-MM-DD>.<ext>` (sama dengan nama dari API). */
export function exportName(ext: string): string {
  const id = usePlanner.getState().caseData.meta.id
  const safe = `${id}_${exportLabel()}`.replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '')
  return `${safe}_${today()}.${ext}`
}

export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

/** Permintaan laporan: kasus kerja + hasil skenario/tornado layar 11 terakhir bila sudah dihitung. */
export function reportRequest(): ReportRequest {
  const st = usePlanner.getState()
  return {
    case: st.workCase(),
    scenarios: st.scen.status === 'ok' ? st.scen.response ?? null : null,
    sensitivity: st.sens.status === 'ok' ? st.sens.response ?? null : null,
    label: exportLabel(),
  }
}

export async function exportFile(kind: 'xlsx' | 'trace'): Promise<void> {
  const blob = await postExport(kind, reportRequest())
  saveBlob(blob, exportName(kind === 'xlsx' ? 'xlsx' : 'csv'))
}

/** Tahap 12a: kasus kerja dalam template Excel standar (input yang bisa diedit lalu di-import lagi). */
export async function exportTemplate(): Promise<void> {
  const blob = await postTemplateExport({ case: usePlanner.getState().workCase(), label: exportLabel() })
  saveBlob(blob, exportName('xlsx').replace(/_(\d{4}-\d{2}-\d{2})\.xlsx$/, '_template_$1.xlsx'))
}

/** File kasus JSON: kasus kerja (plans[0] dengan pilihan manual UI, skenario ikut). */
export function exportJson() {
  saveBlob(new Blob([JSON.stringify(usePlanner.getState().workCase(), null, 2)], { type: 'application/json' }), exportName('json'))
}

export interface ReportState {
  status: 'idle' | 'loading' | 'ok' | 'offline' | 'error'
  summary?: Summary
  error?: string
}

/** Rangkuman kasus kerja; dimuat ulang setiap /calculate selesai atau hasil skenario/tornado berubah. */
export function useReport(): ReportState {
  const at = usePlanner((s) => s.calc.at)
  const calcOffline = usePlanner((s) => s.calc.status === 'offline')
  const scen = usePlanner((s) => s.scen.response)
  const sens = usePlanner((s) => s.sens.response)
  const [state, setState] = useState<ReportState>({ status: 'idle' })
  useEffect(() => {
    const ctl = new AbortController()
    const timer = window.setTimeout(() => {
      setState((s) => ({ ...s, status: 'loading' }))
      postReport(reportRequest(), ctl.signal)
        .then((summary) => setState({ status: 'ok', summary }))
        .catch((e: unknown) => {
          if (ctl.signal.aborted) return
          const offline = !(e instanceof ApiError) || e.status >= 500
          setState({ status: offline ? 'offline' : 'error', error: e instanceof Error ? e.message : String(e) })
        })
    }, DEBOUNCE_MS)
    return () => {
      window.clearTimeout(timer)
      ctl.abort()
    }
  }, [at, calcOffline, scen, sens])
  return state
}

const MONEY = /^Rp(\/th)?$/

/** Nilai sel rangkuman sebagai teks (Rp dalam T/M/jt; rasio 2 desimal; bilangan bulat tanpa desimal). */
export function fmtCell(v: number | string | null | undefined, unit: string): string {
  if (v === null || v === undefined) return '–'
  if (typeof v === 'string') return v
  if (MONEY.test(unit)) {
    const a = Math.abs(v)
    if (a >= 1e12) return `${num(v / 1e12, 2)} T`
    if (a >= 1e9) return `${num(v / 1e9, 1)} M`
    if (a >= 1e6) return `${num(v / 1e6, 1)} jt`
    return num(v)
  }
  if (unit === '–') return num(v, 2)
  if (Math.abs(v - Math.round(v)) < 1e-6 || Math.abs(v) >= 1000) return num(v)
  return num(v, Math.abs(v) >= 100 ? 0 : 1)
}

/** Satuan tampil: uang ditulis "Rp" (nilai sudah memakai T/M/jt). */
export const unitLabel = (unit: string) => (MONEY.test(unit) ? 'Rp' : unit)

/** Teks nilai + satuan untuk laci jejak ("Rp 105,18 T", "3 unit"). */
export const valueLabel = (text: string, unit: string) => (MONEY.test(unit) ? `Rp ${text}` : `${text} ${unit === '–' ? '' : unit}`.trim())

/** Konteks laci jejak untuk sel rangkuman (flow / terminal, tahun akhir fase untuk nilai keadaan). */
export function rowCtx(s: Summary, row: SumRow, phase?: number): TraceCtx | undefined {
  const key = row.key ?? undefined
  const c = usePlanner.getState().caseData
  const ctx: TraceCtx = {}
  if (key && c.flows.some((f) => f.id === key)) ctx.flow = key
  else if (key && (key === 'site' || c.kek_site.terminals.some((t) => t.id === key))) ctx.terminal = key
  if (phase !== undefined && row.agg === 'end') ctx.year = s.phases[phase]?.end_year
  return Object.keys(ctx).length ? ctx : undefined
}
