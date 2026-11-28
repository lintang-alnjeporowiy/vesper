import { create } from 'zustand'
import type { CalcResult, Case, OptimizeOptions, OptimizeResult } from './api/case'
import { ApiError, postOptimize } from './api/client'
import { K15 } from './mock/case'
import type { TraceCtx, TraceRef } from './lib/registry'

export const SCREEN_COUNT = 13
export const MAP_SCREEN = 12

type Path = (string | number)[]
export type DrawerTab = 'jejak' | 'review' | 'pengaturan'

/** Status hasil engine (Tahap 4): `offline` = API tidak terjangkau, `error` = API menolak kasus. */
export interface CalcState {
  status: 'idle' | 'loading' | 'ok' | 'offline' | 'error'
  result?: CalcResult
  error?: string
  at?: number
}

/** Status /optimize terakhir (Tahap 9b; layar 10 penuh di 9c). */
export interface OptimState {
  status: 'idle' | 'running' | 'ok' | 'offline' | 'error'
  result?: OptimizeResult
  error?: string
  /** Pilihan manual saat optimasi dijalankan (pembanding "hasil vs manual"). */
  manual?: ManualPlan
  /** Pilihan manual sebelum "Pakai solusi" (untuk "Kembalikan manual"). */
  previous?: ManualPlan
  applied?: boolean
}

/** Rencana manual: kapal per flow (store), kapal per fase, alat & mode perairan (plans[0]). */
export interface ManualPlan {
  shipByFlow: Record<string, string>
  shipByFlowPhase: Record<string, string[]>
  equipment: Record<string, string>
  mode: string
}

/** Pengaturan tampilan per pengguna (disimpan di localStorage browser ini). */
export interface Settings {
  /** Catatan "tidak ada temuan audit langsung" di laci jejak. */
  showNoAuditNote: boolean
  /** Catatan ≠ Excel · A# bila variabel punya temuan audit. */
  showAuditNotes: boolean
  /** Keterangan singkat variabel di laci jejak. */
  showDesc: boolean
  /** Catatan bahwa nilai turunan placeholder hanya ada untuk contoh in.damai. */
  showPlaceholderNote: boolean
  /** Tabel asumsi & celah data di layar 1 (panduan development, bukan untuk pengguna akhir). */
  showDevNotes: boolean
}

export const DEFAULT_SETTINGS: Settings = { showNoAuditNote: false, showAuditNotes: true, showDesc: true, showPlaceholderNote: true, showDevNotes: false }
const SETTINGS_KEY = 'tpt-planner.settings'

function loadSettings(): Settings {
  try {
    const raw = window.localStorage.getItem(SETTINGS_KEY)
    return raw ? { ...DEFAULT_SETTINGS, ...(JSON.parse(raw) as Partial<Settings>) } : DEFAULT_SETTINGS
  } catch {
    return DEFAULT_SETTINGS
  }
}

function saveSettings(s: Settings) {
  try {
    window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(s))
  } catch {
    /* penyimpanan diblokir: pengaturan berlaku sampai halaman dimuat ulang */
  }
}

function setAt<T>(obj: T, path: Path, value: unknown): T {
  const copy = structuredClone(obj) as Record<string | number, unknown>
  let cur = copy as Record<string | number, unknown>
  for (let i = 0; i < path.length - 1; i++) cur = cur[path[i]] as Record<string | number, unknown>
  cur[path[path.length - 1]] = value
  return copy as T
}

interface PlannerState {
  caseData: Case
  baseline: Case
  /** Jalur input yang diubah sejak hitung terakhir (kunci = path digabung titik). */
  dirty: Record<string, { label: string; from: unknown; to: unknown }>
  screen: number
  year: number
  flowId: string
  shipByFlow: Record<string, string>
  /** Opsi ganti kapal per fase (Tahap 9b): flow → kapal per tahap; dikirim sebagai ship_by_flow_phase. */
  shipByFlowPhase: Record<string, string[]>
  traceOpen: boolean
  trace: TraceRef
  /** Riwayat jejak untuk tombol kembali di laci. */
  traceHistory: TraceRef[]
  /** Tab aktif di laci kanan. */
  drawerTab: DrawerTab
  settings: Settings
  /** Hasil /calculate terakhir untuk kasus aktif. */
  calc: CalcState
  setCalc: (patch: Partial<CalcState>) => void
  /** Dinaikkan untuk memaksa /calculate ulang (Hitung ulang, coba lagi saat API mati). */
  calcNonce: number
  retryCalc: () => void
  optim: OptimState
  /** Jalankan /optimize atas kasus aktif; pilihan manual (kapal store, alat & mode plans[0]) jadi plan acuan. */
  runOptimize: (options?: Partial<OptimizeOptions>) => Promise<void>
  /** "Pakai solusi": kapal (store + plans[0]), kapal per fase, alat & mode ditulis ke rencana aktif. */
  applySolution: () => void
  /** Pulihkan pilihan manual sebelum "Pakai solusi". */
  restoreManual: () => void
  setScreen: (n: number) => void
  setYear: (y: number) => void
  setFlow: (id: string) => void
  setShip: (flowId: string, shipId: string) => void
  setInput: (path: Path, value: unknown, label: string) => void
  recalc: () => void
  /** `open: false` = ganti variabel tanpa membuka laci yang sedang ditutup (dipakai peta variabel). */
  showTrace: (id: string, ctx?: TraceCtx, value?: string, opts?: { open?: boolean }) => void
  /** Peta variabel tanpa menu kiri (tampilan lebar). */
  mapWide: boolean
  setMapWide: (v: boolean) => void
  traceBack: () => void
  toggleTrace: () => void
  setDrawerTab: (t: DrawerTab) => void
  setSetting: <K extends keyof Settings>(key: K, value: Settings[K]) => void
  resetSettings: () => void
}

function currentManual(st: PlannerState): ManualPlan {
  const p = st.caseData.plans?.[0]
  return { shipByFlow: { ...st.shipByFlow }, shipByFlowPhase: { ...st.shipByFlowPhase }, equipment: { ...(p?.equipment_by_terminal ?? {}) }, mode: p?.waterside_mode ?? 'trestle' }
}

type SetFn = (patch: Partial<PlannerState>) => void

/** Tulis rencana ke plans[0] (input berubah) dan pilihan kapal di store; /calculate ikut terhitung ulang. */
function writePlan(get: () => PlannerState, set: SetFn, setInput: PlannerState['setInput'], m: ManualPlan, why: string) {
  setInput(['plans', 0, 'ship_by_flow'], { ...m.shipByFlow }, `Kapal per flow (${why})`)
  setInput(['plans', 0, 'ship_by_flow_phase'], { ...m.shipByFlowPhase }, `Kapal per fase (${why})`)
  setInput(['plans', 0, 'equipment_by_terminal'], { ...m.equipment }, `Alat per terminal (${why})`)
  setInput(['plans', 0, 'waterside_mode'], m.mode, `Mode perairan (${why})`)
  set({ shipByFlow: { ...get().shipByFlow, ...m.shipByFlow }, shipByFlowPhase: { ...m.shipByFlowPhase } })
}

function screenFromHash(): number {
  const n = Number(window.location.hash.replace('#/', ''))
  return Number.isInteger(n) && n >= 0 && n < SCREEN_COUNT ? n : 6
}

const plan = K15.plans?.[0]

export const usePlanner = create<PlannerState>((set, get) => ({
  caseData: K15,
  baseline: K15,
  dirty: {},
  screen: screenFromHash(),
  year: 10,
  flowId: 'in.damai',
  shipByFlow: { ...(plan?.ship_by_flow ?? {}) },
  shipByFlowPhase: { ...(plan?.ship_by_flow_phase ?? {}) },
  traceOpen: true,
  mapWide: false,
  trace: { id: 'voyage.rtd', ctx: { flow: 'in.damai', ship: 'ship.aetos', year: 10 } },
  traceHistory: [],
  drawerTab: 'jejak',
  settings: loadSettings(),
  calc: { status: 'idle' },
  calcNonce: 0,
  retryCalc: () => set({ calcNonce: get().calcNonce + 1 }),
  optim: { status: 'idle' },
  runOptimize: async (options) => {
    const { optim, caseData } = get()
    if (optim.status === 'running') return
    const manual = currentManual(get())
    const plans = (caseData.plans ?? []).map((p, i) => (i === 0 ? { ...p, ship_by_flow: manual.shipByFlow, ship_by_flow_phase: manual.shipByFlowPhase } : p))
    set({ optim: { ...optim, status: 'running', error: undefined } })
    try {
      const result = await postOptimize({ case: { ...caseData, plans }, options: options ? (options as OptimizeOptions) : null })
      set({ optim: { status: 'ok', result, manual, previous: get().optim.previous, applied: false } })
    } catch (e) {
      const offline = !(e instanceof ApiError) || e.status >= 500
      set({ optim: { ...get().optim, status: offline ? 'offline' : 'error', error: e instanceof Error ? e.message : String(e) } })
    }
  },
  applySolution: () => {
    const { optim, setInput } = get()
    const sol = optim.result?.plan
    if (!sol) return
    const previous = currentManual(get())
    writePlan(get, set, setInput, { shipByFlow: sol.ship_by_flow, shipByFlowPhase: sol.ship_by_flow_phase ?? {}, equipment: sol.equipment_by_terminal, mode: sol.waterside_mode }, 'solusi optimasi')
    set({ optim: { ...get().optim, previous, applied: true } })
  },
  restoreManual: () => {
    const { optim, setInput } = get()
    if (!optim.previous) return
    writePlan(get, set, setInput, optim.previous, 'kembali ke manual')
    set({ optim: { ...get().optim, previous: undefined, applied: false } })
  },
  setCalc: (patch) => set({ calc: { ...get().calc, ...patch } }),
  setScreen: (n) => {
    window.location.hash = `#/${n}`
    set({ screen: n })
  },
  setYear: (y) => set({ year: y }),
  setFlow: (id) => set({ flowId: id }),
  // kapal tunggal untuk flow berfase membuang fasenya (sama dengan override tunggal di engine)
  setShip: (flowId, shipId) => {
    const { [flowId]: _dropped, ...phases } = get().shipByFlowPhase
    set({ shipByFlow: { ...get().shipByFlow, [flowId]: shipId }, shipByFlowPhase: phases })
  },
  setInput: (path, value, label) => {
    const key = path.join('.')
    const { caseData, baseline, dirty } = get()
    let from: unknown = baseline
    for (const p of path) from = (from as Record<string | number, unknown>)?.[p]
    const next = { ...dirty }
    if (from === value) delete next[key]
    else next[key] = { label, from, to: value }
    set({ caseData: setAt(caseData, path, value), dirty: next })
  },
  // Engine (modul demand) menghitung otomatis lewat useEngineSync; hitung ulang menandai input sebagai baseline baru.
  recalc: () => set({ baseline: get().caseData, dirty: {}, calcNonce: get().calcNonce + 1 }),
  showTrace: (id, ctx, value, opts) => {
    const { trace, traceHistory } = get()
    const same = trace.id === id && JSON.stringify(trace.ctx) === JSON.stringify(ctx)
    set({
      trace: { id, ctx, value },
      traceOpen: opts?.open === false ? get().traceOpen : true,
      drawerTab: 'jejak',
      traceHistory: same ? traceHistory : [...traceHistory, trace].slice(-30),
    })
  },
  traceBack: () => {
    const h = get().traceHistory
    if (h.length) set({ trace: h[h.length - 1], traceHistory: h.slice(0, -1) })
  },
  toggleTrace: () => set({ traceOpen: !get().traceOpen }),
  setMapWide: (v) => set({ mapWide: v }),
  setDrawerTab: (t) => set({ drawerTab: t, traceOpen: true }),
  setSetting: (key, value) => {
    const settings = { ...get().settings, [key]: value }
    saveSettings(settings)
    set({ settings })
  },
  resetSettings: () => {
    saveSettings(DEFAULT_SETTINGS)
    set({ settings: DEFAULT_SETTINGS })
  },
}))

window.addEventListener('hashchange', () => usePlanner.setState({ screen: screenFromHash() }))

