import { create } from 'zustand'
import type { CalcResult, Case, OptimizeOptions, OptimizeResult, Scenario, ScenarioResponse, ScenarioResult, SensParam, SensRequest, SensResponse } from './api/case'
type SensRequestKpis = SensRequest['kpis']
import { ApiError, postOptimize, postScenarios, postSensitivity } from './api/client'
import { runHeavy } from './lib/jobs'
import { K15 } from './mock/case'
import type { TraceCtx, TraceRef } from './lib/registry'

export const SCREEN_COUNT = 14
export const MAP_SCREEN = 13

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

/** Status permintaan API skenario / sensitivitas (Tahap 10). */
export interface ReqState<T> {
  status: 'idle' | 'running' | 'ok' | 'offline' | 'error'
  response?: T
  error?: string
}

/** Kasus kerja sebelum "Muat ke kasus aktif" (untuk kembali ke kasus). */
interface WorkSnapshot {
  caseData: Case
  dirty: PlannerState['dirty']
  shipByFlow: Record<string, string>
  shipByFlowPhase: Record<string, string[]>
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
  /** Tahap 10: hasil /scenarios & /sensitivity terakhir. */
  scen: ReqState<ScenarioResponse>
  sens: ReqState<SensResponse>
  runScenarios: () => Promise<void>
  runSensitivity: (scenarioId: string | null, params: SensParam[] | null) => Promise<void>
  /** Tahap 17b: hasil tersimpan (antrean) untuk versi kasus yang dibuka — tampil tanpa menghitung ulang. */
  setStoredResults: (r: { optimize?: OptimizeResult; scenarios?: ScenarioResponse; sensitivity?: SensResponse }) => void
  /** Ubah daftar skenario kasus (input berubah). */
  setScenarios: (list: Scenario[], label: string) => void
  /** Skenario yang dimuat ke kasus aktif (null = kasus). */
  activeScenario: { id: string; name: string } | null
  scenarioPrev?: WorkSnapshot
  /** "Muat ke kasus aktif": perubahan parameter & rencana skenario ditulis ke kasus kerja (input berubah). */
  loadScenario: (r: ScenarioResult) => void
  /** Kembali ke kasus kerja sebelum skenario dimuat. */
  restoreCase: () => void
  /** Kasus kerja seperti dikirim ke API (plans[0] = pilihan manual UI). */
  workCase: () => Case
  /** Tahap 17a: naik setiap openCase — tautan ruang kerja hanya berlaku untuk pembukaan yang sama. */
  openSeq: number
  /** Buka kasus (import JSON): kasus kerja, baseline, kapal dari plans[0]; hasil optimasi/skenario lama dibuang. */
  openCase: (c: Case) => void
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
  /** Tahap 13b: menu langkah sebagai panel di layar sempit (< 768 px). */
  navOpen: boolean
  setNavOpen: (v: boolean) => void
  /** Tahap 16a: pop-up mode wizard (Kasus baru di layar 0 / tombol Wizard di bar atas). */
  wizardOpen: boolean
  setWizardOpen: (v: boolean) => void
  traceBack: () => void
  toggleTrace: () => void
  setDrawerTab: (t: DrawerTab) => void
  setSetting: <K extends keyof Settings>(key: K, value: Settings[K]) => void
  resetSettings: () => void
}

/** Kasus yang dikirim ke API: plans[0] memuat pilihan manual UI (kapal store & per fase). */
function withManualPlan(st: PlannerState): Case {
  const m = currentManual(st)
  const plans = (st.caseData.plans ?? []).map((p, i) => (i === 0 ? { ...p, ship_by_flow: m.shipByFlow, ship_by_flow_phase: m.shipByFlowPhase } : p))
  return { ...st.caseData, plans }
}

function failure(e: unknown): { status: 'idle' | 'offline' | 'error'; error: string } {
  if (e instanceof DOMException && e.name === 'AbortError') return { status: 'idle', error: 'dibatalkan' }
  const offline = !(e instanceof ApiError) || e.status >= 500
  return { status: offline ? 'offline' : 'error', error: e instanceof Error ? e.message : String(e) }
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
  // Tahap 13b: di bawah 1280 px laci jejak menutupi konten, jadi mulai tertutup
  traceOpen: typeof window === 'undefined' || window.innerWidth >= 1280,
  mapWide: false,
  navOpen: false,
  wizardOpen: false,
  setWizardOpen: (v) => set({ wizardOpen: v }),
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
      const req = { case: { ...caseData, plans }, options: options ? (options as OptimizeOptions) : null }
      const result = await runHeavy<OptimizeResult>('optimize', req, () => postOptimize(req))
      set({ optim: { status: 'ok', result, manual, previous: get().optim.previous, applied: false } })
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') {
        set({ optim: { ...get().optim, status: get().optim.result ? 'ok' : 'idle', error: 'optimasi dibatalkan' } })
        return
      }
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
  scen: { status: 'idle' },
  sens: { status: 'idle' },
  activeScenario: null,
  runScenarios: async () => {
    if (get().scen.status === 'running') return
    set({ scen: { ...get().scen, status: 'running', error: undefined } })
    try {
      const req = { case: withManualPlan(get()), scenario_ids: null, include_active: true, time_limit: 60 }
      const response = await runHeavy<ScenarioResponse>('scenarios', req, () => postScenarios(req))
      set({ scen: { status: 'ok', response } })
    } catch (e) {
      set({ scen: { ...get().scen, ...failure(e) } })
    }
  },
  runSensitivity: async (scenarioId, params) => {
    if (get().sens.status === 'running') return
    set({ sens: { ...get().sens, status: 'running', error: undefined } })
    try {
      const req = { case: withManualPlan(get()), scenario_id: scenarioId, params, kpis: ['npv', 'annuity_ton', 'annuity_teu'] as SensRequestKpis, time_limit: 60 }
      const response = await runHeavy<SensResponse>('sensitivity', req, () => postSensitivity(req))
      set({ sens: { status: 'ok', response } })
    } catch (e) {
      set({ sens: { ...get().sens, ...failure(e) } })
    }
  },
  setStoredResults: (r) => {
    const st = get()
    set({
      ...(r.optimize ? { optim: { status: 'ok' as const, result: r.optimize, manual: currentManual(st), previous: undefined, applied: false } } : {}),
      ...(r.scenarios ? { scen: { status: 'ok' as const, response: r.scenarios } } : {}),
      ...(r.sensitivity ? { sens: { status: 'ok' as const, response: r.sensitivity } } : {}),
    })
  },
  setScenarios: (list, label) => get().setInput(['scenarios'], list, label),
  loadScenario: (r) => {
    const st = get()
    const prev: WorkSnapshot = st.scenarioPrev ?? { caseData: st.caseData, dirty: st.dirty, shipByFlow: st.shipByFlow, shipByFlowPhase: st.shipByFlowPhase }
    if (st.scenarioPrev) set({ caseData: prev.caseData, dirty: prev.dirty, shipByFlow: prev.shipByFlow, shipByFlowPhase: prev.shipByFlowPhase })
    for (const ch of r.changes ?? []) get().setInput(ch.path, ch.new, `${r.name}: ${ch.label ?? ch.path.join('.')}`)
    const p = r.plan
    if (p) writePlan(get, set, get().setInput, { shipByFlow: p.ship_by_flow, shipByFlowPhase: p.ship_by_flow_phase ?? {}, equipment: p.equipment_by_terminal, mode: p.waterside_mode }, `skenario ${r.name}`)
    set({ activeScenario: r.id === '__active__' ? null : { id: r.id, name: r.name }, scenarioPrev: prev })
  },
  restoreCase: () => {
    const prev = get().scenarioPrev
    if (!prev) return
    set({ caseData: prev.caseData, dirty: prev.dirty, shipByFlow: prev.shipByFlow, shipByFlowPhase: prev.shipByFlowPhase, activeScenario: null, scenarioPrev: undefined })
  },
  workCase: () => withManualPlan(get()),
  openSeq: 0,
  openCase: (c) => {
    const p = c.plans?.[0]
    const flow = c.flows[0]?.id ?? ''
    set({
      caseData: c, baseline: c, dirty: {}, shipByFlow: { ...(p?.ship_by_flow ?? {}) }, shipByFlowPhase: { ...(p?.ship_by_flow_phase ?? {}) },
      flowId: flow, optim: { status: 'idle' }, scen: { status: 'idle' }, sens: { status: 'idle' }, activeScenario: null, scenarioPrev: undefined,
      // jejak lama menunjuk flow/kapal kasus sebelumnya → mulai lagi dari flow pertama kasus baru
      trace: { id: 'voyage.rtd', ctx: { flow, ship: p?.ship_by_flow?.[flow] ?? p?.ship_by_flow_phase?.[flow]?.[0], year: get().year } },
      traceHistory: [],
      openSeq: get().openSeq + 1,
    })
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
    set({ screen: n, navOpen: false })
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
  setNavOpen: (v) => set({ navOpen: v }),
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

