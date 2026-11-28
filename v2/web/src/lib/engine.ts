// Sambungan ke engine lewat API (Tahap 4): kasus aktif (termasuk editan) dikirim otomatis ke /calculate
// (debounce), hasil disimpan di store. Bila API mati, layar kembali ke placeholder dengan catatan.
import { useEffect, useState } from 'react'
import { ApiError, postCalculate, postCompare } from '../api/client'
import type { CalcRequest, CalcResult, Case, CompareResult, KekSite } from '../api/case'
import { REQUIRED_DEPTH_PH } from '../mock/placeholders'
import { usePlanner, type CalcState } from '../store'
import { num } from './format'
import { VAR, type TraceCtx } from './registry'

const DEBOUNCE_MS = 300
/** Selang coba lagi selama API tidak terjangkau. */
const RETRY_MS = 5000
/** Modul engine yang sudah tersedia. */
export const ENGINE_MODULES: NonNullable<CalcRequest['modules']> = ['demand', 'voyage', 'shipcost', 'terminal', 'storage', 'waterside', 'invest', 'agg']
/** Kunci hasil untuk lingkup tapak (semua terminal): variabel `site×year` dan baris tapak variabel kapal penentu. */
export const SITE = 'site'

/** Pasang sekali di App: hitung ulang setiap kali kasus aktif atau kapal terpilih berubah. */
export function useEngineSync() {
  const caseData = usePlanner((s) => s.caseData)
  const shipByFlow = usePlanner((s) => s.shipByFlow)
  const shipByFlowPhase = usePlanner((s) => s.shipByFlowPhase)
  const setCalc = usePlanner((s) => s.setCalc)
  const nonce = usePlanner((s) => s.calcNonce)
  const offline = usePlanner((s) => s.calc.status === 'offline')
  const retryCalc = usePlanner((s) => s.retryCalc)
  useEffect(() => {
    if (!offline) return
    const t = window.setInterval(retryCalc, RETRY_MS)
    return () => window.clearInterval(t)
  }, [offline, retryCalc])
  useEffect(() => {
    const ctl = new AbortController()
    const timer = window.setTimeout(() => {
      // selama API mati status tetap 'offline' (tanpa kedip) sampai percobaan berhasil
      if (usePlanner.getState().calc.status !== 'offline') setCalc({ status: 'loading' })
      postCalculate({ case: caseData, modules: ENGINE_MODULES, plan_id: null, ship_by_flow: dropPhased(shipByFlow, shipByFlowPhase), ship_by_flow_phase: shipByFlowPhase }, ctl.signal)
        .then((result) => setCalc({ status: 'ok', result, error: undefined, at: Date.now() }))
        .catch((e: unknown) => {
          if (ctl.signal.aborted) return
          const offline = !(e instanceof ApiError) || e.status >= 500
          setCalc({ status: offline ? 'offline' : 'error', result: undefined, error: e instanceof Error ? e.message : String(e) })
        })
    }, DEBOUNCE_MS)
    return () => {
      window.clearTimeout(timer)
      ctl.abort()
    }
  }, [caseData, shipByFlow, shipByFlowPhase, nonce, setCalc])
}

/** Flow berfase tidak ikut override kapal tunggal (override tunggal membuang fase di engine). */
function dropPhased(ships: Record<string, string>, phases: Record<string, string[]>): Record<string, string> {
  return Object.fromEntries(Object.entries(ships).filter(([f]) => !(f in phases)))
}

/** Hasil engine yang berlaku (undefined bila belum ada / API mati). Hasil lama tetap dipakai selama memuat ulang. */
export function useCalc(): CalcState & { ok: boolean } {
  const calc = usePlanner((s) => s.calc)
  return { ...calc, ok: calc.result !== undefined && (calc.status === 'ok' || calc.status === 'loading') }
}

export function isComputed(calc: CalcState, id: string): boolean {
  return calc.result !== undefined && calc.status !== 'offline' && calc.status !== 'error' && calc.result.computed.includes(id)
}

/** Seri tahunan sebuah variabel per flow (indeks 0 = tahun ke-1). */
export function series(result: CalcResult | undefined, id: string, key: string): number[] | undefined {
  const v = result?.values[id]?.[key]
  return Array.isArray(v) ? v : undefined
}

/** Variabel investasi: seri per tahun bangun, indeks 0 = `invest_start_year` (K15: th 0). */
export const isInvest = (id: string) => id.startsWith('invest.')
/** Kunci variabel investasi lingkup tahun (Σ semua komponen). */
export const TOTAL = 'total'

/** Indeks seri untuk tahun `y` (tahun operasi; investasi: tahun bangun). */
export function yearIndex(result: CalcResult | undefined, id: string, y: number): number {
  return isInvest(id) ? y - (result?.invest_start_year ?? 1) : y - 1
}

/** Nilai skalar (atau seri pada tahun `year`) untuk konteks jejak. */
export function computedNumber(result: CalcResult | undefined, id: string, ctx: TraceCtx | undefined, year: number): number | undefined {
  const byKey = result?.values[id]
  if (!byKey) return undefined
  const scope = VAR[id]?.scope ?? ''
  const key = scope === 'ship' ? ctx?.ship : scope.startsWith('site') ? SITE : scope.startsWith('terminal') ? ctx?.terminal : scope === 'year' ? (ctx?.flow ?? TOTAL) : ctx?.flow
  const v = key ? byKey[key] : undefined
  if (v === undefined) return undefined
  return Array.isArray(v) ? v[yearIndex(result, id, ctx?.year ?? year)] : v
}

/** Hasil yang memuat modul investasi (undefined bila belum dihitung / API mati). */
export function withInvest(result: CalcResult | undefined): CalcResult | undefined {
  return result?.modules.includes('invest') ? result : undefined
}

/** Hasil yang memuat modul agregasi (undefined bila belum dihitung / API mati). */
export function withAgg(result: CalcResult | undefined): CalcResult | undefined {
  return result?.modules.includes('agg') ? result : undefined
}

/** Nilai skalar sebuah variabel (mis. agg.annuity, obj.npv). */
export function scalar(result: CalcResult | undefined, id: string, key: string): number | undefined {
  const v = result?.values[id]?.[key]
  return typeof v === 'number' ? v : undefined
}

/** Variabel unit cost agregasi (kunci = flow, 'ton' atau 'TEU'). */
const AGG_UNIT = new Set(['agg.uc', 'agg.pv_uc', 'agg.annuity', 'agg.lcu'])

/** Tahun bangun (label) seri investasi yang bernilai ≠ 0. */
export function buildYears(result: CalcResult | undefined, s: number[] | undefined): number[] {
  const y0 = result?.invest_start_year ?? 1
  return (s ?? []).flatMap((v, i) => (Math.abs(v) > 1e-6 ? [i + y0] : []))
}

/** Σ seri (undefined bila seri tidak ada). */
export const sum = (s: number[] | undefined) => (s ? s.reduce((a, b) => a + b, 0) : undefined)

/** Rupiah ringkas: miliar (M) atau triliun (T). */
export const rp = (x: number | undefined) => (x === undefined ? '–' : Math.abs(x) >= 1e12 ? `Rp ${num(x / 1e12, 2)} T` : `Rp ${num(x / 1e9, 1)} M`)

/** Nilai desain perairan = kebutuhan akhir horizon (engine: berlaku sejak tahun pertama terminal punya tambatan). */
export function designValue(result: CalcResult | undefined, id: string, key: string): number | undefined {
  const s = series(result, id, key)
  return s ? s[s.length - 1] : undefined
}

/** Hasil yang memuat modul perairan (undefined bila belum dihitung / API mati). */
export function withWaterside(result: CalcResult | undefined): CalcResult | undefined {
  return result?.modules.includes('waterside') ? result : undefined
}

/**
 * Garis kedalaman perlu per terminal dan tanda x* (desain akhir horizon) untuk profil batimetri.
 * Tanpa hasil engine: satu garis placeholder.
 */
export function bathyLines(site: KekSite, result: CalcResult | undefined): {
  computed: boolean
  required: { depth: number; label: string }[]
  marks: { at: number; label: string }[]
} {
  const ws = withWaterside(result)
  if (!ws) return { computed: false, required: [{ depth: REQUIRED_DEPTH_PH, label: `kedalaman perlu ${num(REQUIRED_DEPTH_PH, 1)} m · placeholder` }], marks: [] }
  const used = site.terminals.filter((t) => (designValue(ws, 'waterside.depth_req', t.id) ?? 0) > 0)
  return {
    computed: true,
    required: used.map((t) => ({ depth: designValue(ws, 'waterside.depth_req', t.id) ?? 0, label: `${t.id} · kedalaman perlu ${num(designValue(ws, 'waterside.depth_req', t.id), 1)} m` })),
    marks: used.flatMap((t) => {
      const x = designValue(ws, 'waterside.x_star', t.id)
      return x && x > 0 ? [{ at: x, label: `x* ${t.id} ${num(x)} m` }] : []
    }),
  }
}

/** Satuan tampilan: demand dalam satuan flow / satuan kapal, lainnya dari registry. */
export function unitOf(caseData: Case, result: CalcResult | undefined, id: string, flow?: string): string {
  if ((id === 'cargo.demand_unit' || id === 'vessel.payload' || id === 'voyage.q') && flow) return result?.units[flow] === 'TEU' ? 'TEU' : 't'
  if ((id === 'demand.base' || id === 'demand.ratio' || id === 'shipcost.unit') && flow) {
    const u = caseData.flows.find((f) => f.id === flow)?.unit === 'TEU' ? 'TEU' : 't'
    return id === 'shipcost.unit' ? `Rp/${u}` : u
  }
  if (AGG_UNIT.has(id) && flow) {
    const teu = flow === 'TEU' || (flow !== 'ton' && caseData.flows.find((f) => f.id === flow)?.unit === 'TEU')
    return teu ? 'Rp/TEU' : 'Rp/t'
  }
  return VAR[id]?.unit ?? ''
}

export function fmtValue(v: number): string {
  if (Number.isInteger(v) || Math.abs(v) >= 1000) return num(v, 0)
  return num(v, Math.abs(v) < 100 ? 3 : 1)
}

/** Teks nilai hasil engine untuk laci jejak ("358.021 TEU"), undefined bila variabel/konteks belum dihitung. */
export function computedText(caseData: Case, calc: CalcState, id: string, ctx: TraceCtx | undefined, year: number): string | undefined {
  if (!isComputed(calc, id)) return undefined
  const v = computedNumber(calc.result, id, ctx, year)
  if (v === undefined) return undefined
  const u = unitOf(caseData, calc.result, id, ctx?.flow)
  return u ? `${fmtValue(v)} ${u}` : fmtValue(v)
}

/** Bandingkan semua kapal kandidat untuk satu flow lewat /compare (layar 4 & 6); dihitung ulang saat kasus berubah. */
export function useCompare(flowId: string | undefined): { data?: CompareResult; status: 'idle' | 'loading' | 'ok' | 'offline' | 'error'; error?: string } {
  const caseData = usePlanner((s) => s.caseData)
  const shipByFlow = usePlanner((s) => s.shipByFlow)
  const nonce = usePlanner((s) => s.calcNonce)
  const [state, setState] = useState<{ data?: CompareResult; status: 'idle' | 'loading' | 'ok' | 'offline' | 'error'; error?: string; key?: string }>({ status: 'idle' })
  useEffect(() => {
    if (!flowId) return
    const ctl = new AbortController()
    const timer = window.setTimeout(() => {
      setState((s) => ({ ...s, status: 'loading' }))
      postCompare({ case: caseData, flow_id: flowId, plan_id: null, ship_by_flow: shipByFlow, equipment_by_terminal: null }, ctl.signal)
        .then((data) => setState({ data, status: 'ok', key: flowId }))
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
  }, [flowId, caseData, shipByFlow, nonce])
  // hasil flow lain (sebelum respons flow baru tiba) tidak ditampilkan
  return state.data && state.data.flow_id !== flowId ? { status: 'loading' } : state
}

/** Nilai skalar atau seri pada tahun `year` dari sebuah baris kandidat. */
export function rowNumber(values: Record<string, number | number[]> | undefined, id: string, year: number): number | undefined {
  const v = values?.[id]
  if (v === undefined) return undefined
  return Array.isArray(v) ? v[year - 1] : v
}
