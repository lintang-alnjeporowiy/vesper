// Tahap 17a: sesi multi-user & tautan kasus kerja ke ruang kerja (SPEC §9.6). Mode lokal: semua di sini diam.
import { useEffect, useMemo } from 'react'
import { create } from 'zustand'
import type { Case, Me } from '../api/case'
import { ApiError, UNAUTHORIZED_EVENT, authLogout, authMe, fetchHealth, wsCreate, wsDraft, wsFromExample, wsGet, wsSave, wsVersion, wsDiscardDraft } from '../api/client'
import { usePlanner } from '../store'
import { setCaseRefProvider, setMode } from './mode'
import type { OptimizeResult, ScenarioResponse, SensResponse } from '../api/case'
import { jobLatest } from '../api/client'

/** Kasus kerja yang tertaut ke kasus ruang kerja: `head` = versi terakhir di server, `seq` = openSeq saat ditautkan. */
export interface WsLink { id: string; name: string; head: number; seq: number; viewing?: number; draftAt?: string
  /** Tahap 17c: viewer = dibagikan baca-saja (tidak bisa menyimpan; duplikat bila diizinkan) */
  role: 'owner' | 'viewer'; ownerName?: string; canDuplicate?: boolean }

interface SessionState {
  mode: 'unknown' | 'local' | 'multi'
  me: Me | null
  checked: boolean
  link: WsLink | null
  /** JSON kasus kerja (workCase) saat dimuat/disimpan terakhir — pembanding "belum disimpan". */
  savedJson: string | null
  busy: boolean
  msg: { ok: boolean; text: string } | null
  /** naik setiap daftar ruang kerja berubah (layar 0 memuat ulang). */
  listSeq: number
  init: () => Promise<void>
  setMe: (me: Me | null) => void
  logout: () => Promise<void>
  openWs: (id: string) => Promise<void>
  openVersion: (n: number) => Promise<void>
  saveVersion: (note: string) => Promise<boolean>
  saveNew: (source: string, name?: string) => Promise<boolean>
  duplicate: (exampleId: string) => Promise<void>
  discardDraft: () => Promise<void>
  setMsg: (m: SessionState['msg']) => void
}

const work = () => usePlanner.getState().workCase()
/** kasus ruang kerja terakhir per pengguna — dibuka lagi setelah muat ulang (draft tidak hilang saat tab ditutup) */
const lastKey = (uid: number) => `tpt-planner.ws-last.${uid}`
const remember = (id: string) => { const me = useSession.getState().me; if (me) localStorage.setItem(lastKey(me.id), id) }
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

export const useSession = create<SessionState>((set, get) => ({
  mode: 'unknown',
  me: null,
  checked: false,
  link: null,
  savedJson: null,
  busy: false,
  msg: null,
  listSeq: 0,
  init: async () => {
    try {
      const h = await fetchHealth()
      if (h.mode !== 'multi') {
        set({ mode: 'local', checked: true })
        return
      }
      setMode('multi')
      set({ mode: 'multi' })
      try {
        set({ me: await authMe(), checked: true })
      } catch {
        set({ me: null, checked: true })
      }
    } catch {
      set({ mode: 'local', checked: true }) // API mati → perilaku mode lokal (data bawaan web)
    }
  },
  setMe: (me) => set({ me, link: me ? get().link : null }),
  logout: async () => {
    try {
      await authLogout()
    } finally {
      set({ me: null, link: null, savedJson: null, msg: null })
    }
  },
  openWs: async (id) => {
    set({ busy: true })
    try {
      const full = await wsGet(id)
      const p = usePlanner.getState()
      p.openCase(full.case)
      const savedJson = JSON.stringify(work())
      if (full.draft) p.openCase(full.draft)
      const viewer = full.role === 'viewer'
      if (!viewer) remember(full.id)
      if (!full.draft) void loadStored(full.id, full.head_version)
      set({ link: { id: full.id, name: full.name, head: full.head_version, seq: usePlanner.getState().openSeq, draftAt: full.draft_updated_at ?? undefined, role: viewer ? 'viewer' : 'owner', ownerName: full.owner_name, canDuplicate: full.can_duplicate }, savedJson,
        msg: { ok: true, text: viewer ? `Terbuka baca-saja: ${full.name} (dibagikan oleh ${full.owner_name}, versi ${full.head_version}).` : full.draft ? `Terbuka: ${full.name} — memuat perubahan belum disimpan (${new Date(full.draft_updated_at ?? '').toLocaleString('id-ID')}).` : `Terbuka: ${full.name} (versi ${full.head_version}).` } })
    } catch (e) {
      set({ msg: { ok: false, text: `Kasus tidak bisa dibuka: ${errText(e)}` } })
    } finally {
      set({ busy: false })
    }
  },
  openVersion: async (n) => {
    const l = get().link
    if (!l) return
    try {
      const c: Case = await wsVersion(l.id, n)
      usePlanner.getState().openCase(c)
      void loadStored(l.id, n)
      set({ link: { ...l, seq: usePlanner.getState().openSeq, viewing: n === l.head ? undefined : n }, msg: { ok: true, text: n === l.head ? `Versi ${n} (terakhir) dimuat.` : `Versi ${n} dimuat — simpan untuk menjadikannya versi ${l.head + 1}.` } })
    } catch (e) {
      set({ msg: { ok: false, text: `Versi ${n} tidak bisa dimuat: ${errText(e)}` } })
    }
  },
  saveVersion: async (note) => {
    const l = get().link
    if (!l) return false
    set({ busy: true })
    try {
      const c = work()
      const r = await wsSave(l.id, c, note, l.head)
      set({ link: { ...l, head: r.head_version, viewing: undefined, draftAt: undefined }, savedJson: JSON.stringify(c), msg: { ok: true, text: `Tersimpan sebagai versi ${r.head_version}.` }, listSeq: get().listSeq + 1 })
      return true
    } catch (e) {
      set({ msg: { ok: false, text: e instanceof ApiError && e.status === 409 ? errText(e) : `Gagal menyimpan: ${errText(e)}` } })
      return false
    } finally {
      set({ busy: false })
    }
  },
  saveNew: async (source, name) => {
    set({ busy: true })
    try {
      const c = work()
      const r = await wsCreate(c, source, name)
      remember(r.id)
      set({ link: { id: r.id, name: r.name, head: r.head_version, seq: usePlanner.getState().openSeq, role: 'owner' }, savedJson: JSON.stringify(c), msg: { ok: true, text: `Disimpan ke ruang kerja: ${r.name} (versi 1).` }, listSeq: get().listSeq + 1 })
      return true
    } catch (e) {
      set({ msg: { ok: false, text: `Gagal menyimpan ke ruang kerja: ${errText(e)}` } })
      return false
    } finally {
      set({ busy: false })
    }
  },
  duplicate: async (exampleId) => {
    set({ busy: true })
    try {
      const r = await wsFromExample(exampleId)
      set({ listSeq: get().listSeq + 1 })
      await get().openWs(r.id)
    } catch (e) {
      set({ msg: { ok: false, text: `Gagal menduplikat: ${errText(e)}` }, busy: false })
    }
  },
  discardDraft: async () => {
    const l = get().link
    if (!l) return
    await wsDiscardDraft(l.id)
    await get().openWs(l.id)
  },
  setMsg: (msg) => set({ msg }),
}))

/** Tahap 17b: hasil hitung berat tersimpan untuk versi yang dibuka (optimasi, skenario, sensitivitas) → tampil langsung. */
async function loadStored(caseId: string, version: number) {
  try {
    const [o, sc, se] = await Promise.all([jobLatest(caseId, version, 'optimize'), jobLatest(caseId, version, 'scenarios'), jobLatest(caseId, version, 'sensitivity')])
    usePlanner.getState().setStoredResults({ optimize: o?.data as OptimizeResult | undefined, scenarios: sc?.data as ScenarioResponse | undefined, sensitivity: se?.data as SensResponse | undefined })
    if (o || sc || se) useSession.getState().setMsg({ ok: true, text: `Versi ${version}: hasil tersimpan dimuat (${[o && 'optimasi', sc && 'skenario', se && 'sensitivitas'].filter(Boolean).join(', ')}).` })
  } catch {
    /* tanpa hasil tersimpan */
  }
}

// label versi untuk job: hanya bila kasus kerja tertaut dan tidak ada perubahan belum disimpan (isi = versi terakhir)
setCaseRefProvider(() => {
  const s = useSession.getState()
  const l = s.link
  if (!l || l.seq !== usePlanner.getState().openSeq || l.viewing || l.role === 'viewer') return null
  return JSON.stringify(work()) === s.savedJson ? { case_id: l.id, case_version: l.head } : null
})

/** Tautan aktif hanya bila kasus kerja masih hasil pembukaan yang sama (openCase lain = tidak tertaut). */
export function useLink(): WsLink | null {
  const link = useSession((s) => s.link)
  const seq = usePlanner((s) => s.openSeq)
  return link && link.seq === seq ? link : null
}

/** Ada perubahan kasus kerja terhadap versi/draft yang dimuat atau disimpan terakhir. */
export function useUnsaved(): boolean {
  const link = useLink()
  const saved = useSession((s) => s.savedJson)
  const caseData = usePlanner((s) => s.caseData)
  const ships = usePlanner((s) => s.shipByFlow)
  const phases = usePlanner((s) => s.shipByFlowPhase)
  return useMemo(() => {
    void caseData; void ships; void phases
    return !link || JSON.stringify(work()) !== saved
  }, [link, saved, caseData, ships, phases])
}

/** Draft otomatis ke server (debounce 3 s) selama kasus tertaut punya perubahan belum disimpan; 401 → layar masuk. */
export function useSessionEffects() {
  const mode = useSession((s) => s.mode)
  const link = useLink()
  const unsaved = useUnsaved()
  const caseData = usePlanner((s) => s.caseData)
  const ships = usePlanner((s) => s.shipByFlow)
  useEffect(() => {
    const s = useSession.getState()
    const last = s.mode === 'multi' && s.me && !s.link ? localStorage.getItem(lastKey(s.me.id)) : null
    if (last) void s.openWs(last).then(() => { if (!useSession.getState().link) localStorage.removeItem(lastKey(s.me!.id)) })
  }, [])
  useEffect(() => {
    const on401 = () => useSession.getState().setMe(null)
    window.addEventListener(UNAUTHORIZED_EVENT, on401)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, on401)
  }, [])
  useEffect(() => {
    if (mode !== 'multi' || !link || !unsaved || link.role === 'viewer') return
    const t = window.setTimeout(() => {
      wsDraft(link.id, work(), link.head).catch(() => undefined)
    }, 3000)
    return () => window.clearTimeout(t)
  }, [mode, link, unsaved, caseData, ships])
}
