// Tahap 16a: mode wizard sebagai pop-up (SPEC §4.13). Isian per langkah = baris sheet template v2; kasus dibentuk
// engine lewat /wizard/build (inti yang sama dengan import Excel). Draft tersimpan otomatis di localStorage.
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Case, LibraryItem, TemplateIssue, TemplateQuestion, WizardBuildResult, WizardColumn, WizardRows, WizardSchema, WizardSolveResult } from '../api/case'
import { fetchWizardSchema, postTemplateExport, postWizardBuild, postWizardRows, postWizardSolve } from '../api/client'
import { rp } from '../lib/engine'
import { num, pct } from '../lib/format'
import { saveBlob, today } from '../lib/report'
import { CASES } from '../mock/case'
import { usePlanner } from '../store'
import { useSession } from '../lib/session'
import { runHeavy, useJobs } from '../lib/jobs'
import { Badge, Button, Note } from './ui'

type Row = Record<string, unknown>
type Answers = Record<string, unknown>
interface Draft { rows: WizardRows; answers: Answers; step: number; label: string; saved: string }

const DRAFT_KEY = 'tpt-planner.wizard'
const FIRST_ROW = 3
const FLOW = 'Tenant & muatan'

const STEPS = [
  { id: 'mulai', title: 'Mulai', sheets: [] as string[] },
  { id: 'kawasan', title: 'Kawasan & horizon', sheets: ['Fase', 'Parameter'] },
  { id: 'muatan', title: 'Tenant & muatan', sheets: [FLOW, 'Komoditas'] },
  { id: 'pelabuhan', title: 'Pelabuhan', sheets: ['Pelabuhan'] },
  { id: 'kapal', title: 'Kapal', sheets: ['Kapal'] },
  { id: 'alat', title: 'Alat B/M', sheets: ['Alat BM', 'Terminal KEK'] },
  { id: 'periksa', title: 'Periksa', sheets: [] as string[] },
  { id: 'solve', title: 'Solve', sheets: [] as string[] },
  { id: 'rangkuman', title: 'Rangkuman', sheets: [] as string[] },
] as const

/** Kolom yang ditampilkan per sheet (kolom lain tetap tersimpan di baris dan ikut dikirim). */
const VISIBLE: Record<string, string[]> = {
  [FLOW]: ['id', 'tenant.name', 'direction', 'commodity.name', 'cargo_form', 'unit', 'commodity.density_t_m3', 'port_id', 'volume.mode', 'volume.start_year', 'volume.initial', 'volume.maximum', 'volume.growth_rate', 'volume.basis_flow_id', 'volume.ratio', 'kapal_rencana'],
  Pelabuhan: ['id', 'name', 'kind', 'jarak_nm', 'max_draft_m', 'longest_berth_m', 'productivity.mode', 'productivity.value', 'productivity.unit', 'productivity.equipment_count', 'tariff_class', 'berth_type'],
  Kapal: ['id', 'name', 'ship_type', 'dwt_t', 'gt', 'loa_m', 'beam_m', 'draft_m', 'speed_kn', 'me_kw', 'teu_capacity'],
  'Alat BM': ['id', 'name', 'kind', 'terminal_id', 'price_usd'],
  Fase: ['name', 'start_year', 'end_year'],
}

const LABEL: Record<string, string> = {
  id: 'id', name: 'nama', 'tenant.name': 'tenant', direction: 'arah', 'commodity.name': 'komoditas', cargo_form: 'bentuk', unit: 'satuan',
  'commodity.density_t_m3': 'massa jenis', port_id: 'pelabuhan', 'volume.mode': 'mode volume', 'volume.start_year': 'th mulai',
  'volume.initial': 'volume awal', 'volume.maximum': 'volume maks', 'volume.growth_rate': 'pertumbuhan', 'volume.basis_flow_id': 'flow acuan',
  'volume.ratio': 'rasio', kapal_rencana: 'kapal rencana', kind: 'jenis', jarak_nm: 'jarak', max_draft_m: 'draft maks', longest_berth_m: 'dermaga',
  'productivity.mode': 'mode prod.', 'productivity.value': 'produktivitas', 'productivity.unit': 'satuan prod.', 'productivity.equipment_count': 'jml alat',
  tariff_class: 'kelas tarif', berth_type: 'tambatan', ship_type: 'tipe', dwt_t: 'DWT', gt: 'GT', loa_m: 'LOA', beam_m: 'lebar', draft_m: 'draft',
  speed_kn: 'Vs', me_kw: 'daya ME', teu_capacity: 'TEU', terminal_id: 'terminal', price_usd: 'harga', start_year: 'th mulai', end_year: 'th akhir',
}
const PARAM_LABEL: Record<string, string> = {
  'meta.id': 'id kasus (nama berkas)', 'meta.name': 'nama kasus', 'meta.kek_name': 'nama kawasan', 'meta.kek_port_name': 'nama pelabuhan / TERSUS kawasan',
  'meta.location': 'lokasi', 'horizon.years': 'horizon perencanaan', 'horizon.construction_lead_years': 'masa konstruksi sebelum operasi',
  'params.bor_max': 'BOR maksimum', 'params.usd_rate': 'kurs', 'params.fuels[HSD].price_rp_per_l': 'harga HSD', 'params.fuels[MFO].price_rp_per_l': 'harga MFO',
  'params.discount_rate': 'discount rate (WACC)', 'plans[0].waterside_mode': 'mode perairan rencana (trestle / campuran / keruk)',
}
const CHOICE_OVERRIDE: Record<string, string[]> = { 'volume.mode': ['independent', 'ratio'] }
const VOL_IND = ['volume.start_year', 'volume.initial', 'volume.maximum', 'volume.growth_rate']
const VOL_RAT = ['volume.basis_flow_id', 'volume.ratio']
const META_REQUIRED = ['meta.id', 'meta.name', 'meta.kek_name', 'meta.kek_port_name']

/** Angka isian: koma = desimal gaya Indonesia (titik ribuan dibuang), tanpa koma = titik desimal. */
function parseIn(text: string): number | null {
  let t = text.replace(/\s/g, '')
  if (t.includes(',')) t = t.replace(/\./g, '').replace(',', '.')
  const v = Number(t)
  return t !== '' && Number.isFinite(v) ? v : null
}
const fmtIn = (v: unknown) => (v === undefined || v === null ? '' : typeof v === 'number' ? String(v).replace('.', ',') : Array.isArray(v) ? v.join(';') : String(v))

const MODE_TEXT: Record<string, string> = { trestle: 'trestle penuh', mixed: 'trestle + keruk', dredge: 'keruk' }
const TIME_LIMITS = [30, 60, 120]
const stepIdx = (id: string) => STEPS.findIndex((s) => s.id === id)
type SolveState = { status: 'idle' } | { status: 'running'; t0: number } | { status: 'ok'; r: WizardSolveResult; draft: unknown } | { status: 'error'; msg: string }

const slug = (s: unknown) => String(s ?? '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'x'
const empty = (v: unknown) => v === undefined || v === null || (typeof v === 'string' && v.trim() === '')
const isRatio = (r: Row) => r['volume.mode'] === 'ratio' || (empty(r['volume.mode']) && (!empty(r['volume.basis_flow_id']) || !empty(r['volume.ratio'])))
const flowId = (r: Row) => (empty(r['tenant.name']) || empty(r.direction) ? '' : `${r.direction === 'inbound' ? 'in' : 'out'}.${slug(r['tenant.name'])}`)

let schemaPromise: Promise<WizardSchema> | null = null
const loadSchema = () => (schemaPromise ??= fetchWizardSchema().catch((e) => { schemaPromise = null; throw e }))

/** Draft wizard per pengguna di mode multi (Tahap 17a). */
const draftKey = () => {
  const me = useSession.getState().me
  return me ? `${DRAFT_KEY}.${me.id}` : DRAFT_KEY
}

function loadDraft(): Draft | null {
  try {
    const raw = localStorage.getItem(draftKey())
    return raw ? (JSON.parse(raw) as Draft) : null
  } catch {
    return null
  }
}

const PLAN_DEFAULT = { 'plans[0].id': 'rencana', 'plans[0].name': 'Rencana wizard', 'plans[0].description': null }

function emptyRows(): WizardRows {
  return {
    sheets: { [FLOW]: [], Pelabuhan: [], Kapal: [], 'Alat BM': [] },
    parameters: { 'meta.id': '', 'meta.name': '', 'meta.kek_name': '', 'meta.kek_port_name': '', 'meta.location': '', 'meta.description': null, 'meta.extracted_at': null, ...PLAN_DEFAULT },
    advanced: {},
  }
}

/** Galat lokal per sel: wajib kosong & bukan angka. Kunci `baris:kolom`. */
function localErrors(sheet: string, rows: Row[], cols: WizardColumn[]): Map<string, string> {
  const out = new Map<string, string>()
  const by = new Map(cols.map((c) => [c.key, c]))
  rows.forEach((r, i) => {
    const need = cols.filter((c) => c.required).map((c) => c.key)
    if (sheet === FLOW) need.push(...(isRatio(r) ? VOL_RAT : VOL_IND))
    for (const k of need) if (empty(r[k]) && by.has(k)) out.set(`${i}:${k}`, k === 'id' && sheet === FLOW && flowId(r) ? `wajib (usulan ${flowId(r)})` : 'wajib diisi')
    for (const [k, v] of Object.entries(r)) {
      const c = by.get(k)
      if (c && (c.kind === 'num' || c.kind === 'int') && typeof v === 'string' && v.trim() !== '') out.set(`${i}:${k}`, 'bukan angka')
    }
  })
  return out
}

function Cell(props: { col: WizardColumn; value: unknown; choices?: string[]; listId?: string; error?: string; onChange: (v: unknown) => void; label: string }) {
  const { col } = props
  const shown = fmtIn(props.value)
  const [text, setText] = useState(shown)
  const [focus, setFocus] = useState(false)
  const display = focus ? text : shown
  const cls = `h-8 w-full min-w-[84px] rounded-kontrol border bg-white px-1.5 text-[13px] text-hitam ${props.error ? 'border-merah' : 'border-garis'}`
  if (props.choices && !props.listId) {
    return (
      <select aria-label={props.label} aria-invalid={!!props.error} title={props.error} value={shown} onChange={(e) => props.onChange(e.target.value || null)} className={cls}>
        <option value="">—</option>
        {props.choices.map((c) => <option key={c} value={c}>{c}</option>)}
        {shown && !props.choices.includes(shown) && <option value={shown}>{shown}</option>}
      </select>
    )
  }
  const commit = () => {
    const t = text.trim()
    if (t === '') props.onChange(null)
    else if (col.kind === 'num' || col.kind === 'int') props.onChange(parseIn(t) ?? t)
    else props.onChange(t)
  }
  return (
    <input
      aria-label={props.label}
      aria-invalid={!!props.error}
      title={props.error ?? col.desc}
      list={props.listId}
      inputMode={col.kind === 'num' || col.kind === 'int' ? 'decimal' : undefined}
      value={display}
      onFocus={() => { setText(shown); setFocus(true) }}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => { setFocus(false); commit() }}
      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
      className={`${cls} ${col.kind === 'num' || col.kind === 'int' ? 'font-mono' : ''}`}
    />
  )
}

function SheetTable(props: { sheet: string; cols: WizardColumn[]; rows: Row[]; setRows: (r: Row[]) => void; choices: (c: WizardColumn) => string[] | undefined; errors: Map<string, string>; addLabel?: string; newRow?: () => Row }) {
  const { sheet, cols, rows } = props
  const set = (i: number, k: string, v: unknown) => props.setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)))
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-kontrol border border-garis">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr className="bg-permukaan text-left">
              <th className="w-8 px-1.5 py-1.5 font-mono font-normal text-abu">#</th>
              {cols.map((c) => (
                <th key={c.key} scope="col" title={c.desc} className="px-1.5 py-1.5 font-medium whitespace-nowrap">
                  {LABEL[c.key] ?? c.key}{c.required ? <span className="text-merah"> *</span> : null}
                  {c.unit && <span className="font-mono font-normal text-abu"> {c.unit}</span>}
                </th>
              ))}
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-garis">
                <td className="px-1.5 font-mono text-abu">{i + 1}</td>
                {cols.map((c) => {
                  const ch = props.choices(c)
                  const isRef = !!c.ref
                  return (
                    <td key={c.key} className="px-1 py-1">
                      <Cell col={c} value={r[c.key]} choices={ch} listId={isRef && ch ? `wz-${sheet}-${c.key}`.replace(/[^a-zA-Z0-9-]/g, '-') : undefined} error={props.errors.get(`${i}:${c.key}`)} onChange={(v) => set(i, c.key, v)} label={`${sheet} baris ${i + 1} ${LABEL[c.key] ?? c.key}`} />
                    </td>
                  )
                })}
                <td className="px-1">
                  <button type="button" aria-label={`hapus baris ${i + 1}`} onClick={() => props.setRows(rows.filter((_, j) => j !== i))} className="h-8 w-8 cursor-pointer rounded-kontrol border-0 bg-transparent text-abu hover:bg-permukaan hover:text-merah">×</button>
                </td>
              </tr>
            ))}
            {!rows.length && (
              <tr><td colSpan={cols.length + 2} className="px-2 py-3 text-abu">Belum ada baris.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {cols.filter((c) => c.ref && props.choices(c)).map((c) => (
        <datalist key={c.key} id={`wz-${sheet}-${c.key}`.replace(/[^a-zA-Z0-9-]/g, '-')}>
          {props.choices(c)!.map((x) => <option key={x} value={x} />)}
        </datalist>
      ))}
      <span><Button size="sm" variant="tipis" onClick={() => props.setRows([...rows, props.newRow ? props.newRow() : {}])}>{props.addLabel ?? 'Tambah baris'}</Button></span>
    </div>
  )
}

/** Catatan engine (galat & pertanyaan) untuk sheet langkah ini; pertanyaan dijawab langsung ke sel. */
function EngineNotes(props: { sheets: readonly string[]; res: WizardBuildResult | null; busy: boolean; onAnswer: (q: TemplateQuestion, v: unknown) => void; onJump?: (sheet: string) => void }) {
  const issues = (props.res?.issues ?? []).filter((i) => !props.sheets.length || props.sheets.includes(i.sheet))
  const qs = (props.res?.questions ?? []).filter((q) => !props.sheets.length || props.sheets.includes(q.sheet))
  if (!issues.length && !qs.length) return props.busy ? <Note>Engine memeriksa isian…</Note> : null
  return (
    <div className="flex flex-col gap-1.5 rounded-kontrol border border-garis p-3" role="status">
      <span className="text-[13px] font-medium">Catatan engine</span>
      {issues.slice(0, 15).map((i: TemplateIssue, k) => (
        <span key={k} className="text-[13px] text-merah">
          <span className="font-mono">{i.sheet}{i.row ? ` baris ${i.row - FIRST_ROW + 1}` : ''}{i.column ? ` (kolom ${i.column})` : ''}</span> — {i.msg}
          {props.onJump && <button type="button" onClick={() => props.onJump!(i.sheet)} className="ml-1.5 cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">perbaiki</button>}
        </span>
      ))}
      {issues.length > 15 && <Note>… {issues.length - 15} galat lain</Note>}
      {qs.map((q) => <QuestionRow key={q.id} q={q} onAnswer={props.onAnswer} onJump={props.onJump} />)}
    </div>
  )
}

function QuestionRow({ q, onAnswer, onJump }: { q: TemplateQuestion; onAnswer: (q: TemplateQuestion, v: unknown) => void; onJump?: (sheet: string) => void }) {
  const [v, setV] = useState(q.suggested == null ? '' : String(q.suggested))
  const label = q.row ? q.label.replace(`baris ${q.row}`, `baris ${q.row - FIRST_ROW + 1}`) : q.label
  const value = () => (q.kind === 'num' || q.kind === 'int' ? parseIn(v) ?? v : v)
  return (
    <span className="flex flex-wrap items-center gap-2 text-[13px]">
      {q.level === 'wajib' ? <Badge kind="asumsi">wajib</Badge> : <Badge kind="placeholder">disarankan</Badge>}
      <span className="min-w-0 grow basis-60">{label}{q.reason ? <span className="text-abu"> — {q.reason}</span> : null}</span>
      {q.choices ? (
        <select aria-label={label} value={v} onChange={(e) => setV(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-1.5 text-[13px] text-hitam">
          <option value="">(kosong)</option>
          {q.choices.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      ) : (
        <input aria-label={label} value={v} onChange={(e) => setV(e.target.value)} placeholder={q.level === 'wajib' ? 'isi' : '(kosong)'} className="h-8 w-32 rounded-kontrol border border-garis bg-white px-1.5 font-mono text-[13px] text-hitam" />
      )}
      {q.unit && <span className="font-mono text-abu">{q.unit}</span>}
      <Button size="sm" onClick={() => onAnswer(q, value())} disabled={q.level === 'wajib' && !v.trim()}>{q.level === 'wajib' || v.trim() ? 'Isi' : 'Biarkan kosong'}</Button>
      {onJump && <button type="button" onClick={() => onJump(q.sheet)} className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">ke langkah</button>}
    </span>
  )
}

function Library(props: { items: LibraryItem[]; selected: Set<string>; toggle: (it: LibraryItem) => void; describe: (r: Row) => string; filterKey: string; filters: string[] }) {
  const [q, setQ] = useState('')
  const [f, setF] = useState('')
  const shown = props.items.filter((it) => (!f || it.row[props.filterKey] === f) && (!q || `${it.row.id} ${it.row.name}`.toLowerCase().includes(q.toLowerCase())))
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <input aria-label="cari di pustaka" value={q} onChange={(e) => setQ(e.target.value)} placeholder="cari nama / id" className="h-8 w-48 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam" />
        <select aria-label="saring pustaka" value={f} onChange={(e) => setF(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam">
          <option value="">semua</option>
          {props.filters.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <span className="self-center font-mono text-[13px] text-abu">{props.selected.size} dipilih · {shown.length} tampil</span>
      </div>
      <ul className="m-0 grid max-h-56 list-none grid-cols-1 gap-x-4 overflow-y-auto rounded-kontrol border border-garis p-2 sm:grid-cols-2">
        {shown.map((it) => {
          const id = String(it.row.id)
          return (
            <li key={id}>
              <label className="flex cursor-pointer items-start gap-2 py-1 text-[13px]">
                <input type="checkbox" checked={props.selected.has(id)} onChange={() => props.toggle(it)} className="mt-0.5" />
                <span className="flex flex-col">
                  <span>{String(it.row.name ?? id)}</span>
                  <span className="font-mono text-abu">{props.describe(it.row)} · {it.sources.map((s) => s.split('-')[0].toUpperCase()).join(', ')}</span>
                </span>
              </label>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function Tile(props: { label: string; value: string; note?: string; strong?: boolean }) {
  return (
    <div className={`flex min-w-[150px] grow basis-0 flex-col gap-1 border-l-2 px-3 py-1 ${props.strong ? 'border-hitam' : 'border-garis'}`}>
      <span className="text-[13px] text-abu">{props.label}</span>
      <span className={`font-mono leading-tight ${props.strong ? 'text-[24px]' : 'text-lg'}`}>{props.value}</span>
      {props.note && <span className="text-[13px] text-abu">{props.note}</span>}
    </div>
  )
}

/** Rangkuman hasil Solve: semua angka dari engine (KPI calculate atas rencana optimum & rencana isian). */
function Summary({ r }: { r: WizardSolveResult }) {
  const c = r.case
  const k = r.kpi
  if (!c || !k || !r.plan) return <span className="text-[13px] text-merah">Optimasi tidak menemukan rencana ({r.status}). {r.notes.join('; ')}</span>
  const ships = new Map(c.ships.map((s) => [s.id, s.name]))
  const eq = new Map(c.equipment.map((e) => [e.id, e.name]))
  const tenants = new Map(c.tenants.map((t) => [t.id, t.name]))
  const coms = new Map(c.commodities.map((x) => [x.id, x.name]))
  const base = r.kpi_plan?.npv
  const saving = base !== undefined && base !== null ? base - k.npv : null
  const plan = r.plan
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge kind="dihitung">dihitung engine</Badge>
        <span className="text-[13px]">{r.proven ? 'optimum terbukti (MILP, gap ≤ 0,1 %)' : `belum terbukti optimum — ${r.status}`} · {num(r.seconds, r.seconds < 1 ? 2 : 1)} s</span>
      </div>
      <div className="flex flex-wrap gap-y-3">
        <Tile strong label="NPV biaya total · optimum" value={rp(k.npv)} />
        <Tile label="NPV rencana isian" value={base !== undefined && base !== null ? rp(base) : '–'} note={base == null ? `belum lengkap: ${Object.keys(r.plan_incomplete).length} flow tanpa hasil` : undefined} />
        <Tile label="Penghematan" value={saving !== null && base ? `${rp(saving)} · ${pct(saving / base, 2)}` : '–'} />
        <Tile label="Mode perairan" value={MODE_TEXT[plan.waterside_mode] ?? plan.waterside_mode} />
      </div>
      <div className="flex flex-wrap gap-y-3">
        {Object.entries(k.lcu).map(([g, v]) => <Tile key={g} label={`Levelized unit cost · ${g}`} value={`${num(v)} Rp/${g === 'ton' ? 't' : 'TEU'}`} />)}
        <Tile label="Investasi total (nominal)" value={rp(k.invest_total)} />
        <Tile label="Kapal tahun terakhir" value={`${num(k.ships_end)} unit`} />
        {Object.entries(k.berths_end).filter(([, n]) => n > 0).map(([t, n]) => <Tile key={t} label={`Tambatan ${t} · BOR akhir`} value={`${num(n)} · ${r.bor_end[t] !== undefined ? pct(r.bor_end[t], 1) : '–'}`} />)}
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="border-b border-hitam pb-1.5 text-sm font-semibold">Kapal per flow (optimum)</span>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead><tr className="text-left text-abu"><th className="py-1.5 pr-3 font-medium">Flow</th><th className="py-1.5 pr-3 font-medium">Tenant · komoditas</th><th className="py-1.5 font-medium">Kapal</th></tr></thead>
            <tbody>
              {c.flows.map((f) => {
                const ph = plan.ship_by_flow_phase?.[f.id]
                const sid = plan.ship_by_flow[f.id]
                return (
                  <tr key={f.id} className="border-t border-garis">
                    <td className="py-1.5 pr-3 font-mono">{f.id}</td>
                    <td className="py-1.5 pr-3">{tenants.get(f.tenant_id) ?? f.tenant_id} · {coms.get(f.commodity_id) ?? f.commodity_id}</td>
                    <td className="py-1.5">{ph?.length ? ph.map((x) => ships.get(x) ?? x).join(' → ') : sid ? ships.get(sid) ?? sid : '–'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="border-b border-hitam pb-1.5 text-sm font-semibold">Alat B/M per terminal (optimum)</span>
        {Object.entries(plan.equipment_by_terminal).map(([t, e]) => <span key={t} className="text-[13px]"><span className="font-mono">{t}</span> — {eq.get(e) ?? e}</span>)}
      </div>
      {r.notes.length > 0 && <Note>{r.notes.join(' · ')}</Note>}
      <Note>Rencana optimum disimpan sebagai rencana pertama kasus; rencana isian wizard tetap tersimpan sebagai rencana kedua. Di mode lengkap semua angka bisa ditelusuri lewat laci jejak.</Note>
    </div>
  )
}

export function Wizard() {
  const setOpen = usePlanner((s) => s.setWizardOpen)
  const caseData = usePlanner((s) => s.caseData)
  const openCase = usePlanner((s) => s.openCase)
  const setScreen = usePlanner((s) => s.setScreen)
  const [schema, setSchema] = useState<WizardSchema | null>(null)
  const [schemaErr, setSchemaErr] = useState<string | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [step, setStep] = useState(0)
  const [res, setRes] = useState<WizardBuildResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [startBusy, setStartBusy] = useState<string | null>(null)
  const [tried, setTried] = useState(false)
  const [example, setExample] = useState(CASES[0]?.id ?? '')
  const titleRef = useRef<HTMLHeadingElement>(null)
  const stepHead = useRef<HTMLHeadingElement>(null)
  const firstStep = useRef(true)
  const savedDraft = useMemo(() => loadDraft(), [])
  const [opener] = useState(() => (typeof document === 'undefined' ? null : (document.activeElement as HTMLElement | null)))
  const [solve, setSolve] = useState<SolveState>({ status: 'idle' })
  const [timeLimit, setTimeLimit] = useState(60)
  const [now, setNow] = useState(0)
  const solveAbort = useRef<AbortController | null>(null)
  const [exporting, setExporting] = useState(false)
  const job = useJobs((s) => (s.active?.kind === 'solve' ? s.active : null))

  useEffect(() => {
    loadSchema().then(setSchema).catch((e: unknown) => setSchemaErr(e instanceof Error ? e.message : String(e)))
    titleRef.current?.focus()
    return () => opener?.focus() // fokus kembali ke tombol pembuka
  }, [opener])
  // fokus ke judul langkah saat berpindah langkah (pembaca layar & keyboard)
  useEffect(() => {
    if (firstStep.current) {
      firstStep.current = false
      return
    }
    stepHead.current?.focus()
    document.querySelector('[aria-current="step"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [step])
  useEffect(() => {
    if (solve.status !== 'running') return
    const t = window.setInterval(() => setNow(Date.now()), 500)
    return () => window.clearInterval(t)
  }, [solve.status])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setOpen])
  // draft otomatis
  useEffect(() => {
    if (draft) localStorage.setItem(draftKey(), JSON.stringify({ ...draft, step, saved: new Date().toISOString() }))
  }, [draft, step])
  // pemeriksaan engine (debounce)
  useEffect(() => {
    if (!draft || step === 0) return
    const ac = new AbortController()
    const t = window.setTimeout(() => {
      setBusy(true)
      // jawaban sel yang selnya kini terisi tidak dikirim (isian tabel menang)
      const eff = Object.fromEntries(Object.entries(draft.answers).filter(([id]) => {
        const [sh, key, row] = id.split('!')
        const r = /^\d+$/.test(row ?? '') ? (draft.rows.sheets[sh] as Row[] | undefined)?.[Number(row) - FIRST_ROW] : undefined
        return !r || empty(r[key])
      }))
      postWizardBuild(draft.rows, eff, ac.signal)
        .then((r) => setRes(r))
        .catch((e: unknown) => { if (!(e instanceof DOMException)) setRes({ case: null, questions: [], issues: [{ sheet: '-', msg: `engine tidak terjangkau: ${e instanceof Error ? e.message : String(e)}` }], warnings: [] }) })
        .finally(() => setBusy(false))
    }, 500)
    return () => { ac.abort(); window.clearTimeout(t) }
  }, [draft, step])

  const sheetCols = (sheet: string): WizardColumn[] => schema?.sheets.find((s) => s.sheet === sheet)?.columns ?? []
  const rowsOf = (sheet: string): Row[] => (draft?.rows.sheets[sheet] as Row[] | undefined) ?? []
  const setRowsOf = (sheet: string, rows: Row[]) => setDraft((d) => (d ? { ...d, rows: { ...d.rows, sheets: { ...d.rows.sheets, [sheet]: rows } } } : d))
  const setParam = (path: string, v: unknown) => setDraft((d) => (d ? { ...d, rows: { ...d.rows, parameters: { ...d.rows.parameters, [path]: v } } } : d))
  const ids = (sheet: string) => rowsOf(sheet).map((r) => r.id).filter((x): x is string => typeof x === 'string' && x !== '')
  const forms = [...new Set(rowsOf(FLOW).map((r) => r.cargo_form).filter((x): x is string => typeof x === 'string'))]

  const visibleCols = (sheet: string): WizardColumn[] => {
    const all = sheetCols(sheet)
    const keys = [...(VISIBLE[sheet] ?? [])]
    if (sheet === 'Alat BM') for (const f of forms) keys.push(`productivity.${f}.unload`, `productivity.${f}.load`, `productivity.${f}.unit`)
    return keys.map((k) => all.find((c) => c.key === k)).filter((c): c is WizardColumn => !!c)
  }
  const choices = (c: WizardColumn): string[] | undefined => {
    if (CHOICE_OVERRIDE[c.key]) return CHOICE_OVERRIDE[c.key]
    if (c.ref) {
      const sh = c.ref.split('!')[0].replace(/'/g, '')
      if (sh === 'Terminal KEK') return schema?.terminals.map((t) => String(t.id))
      if (c.key === 'kapal_rencana') {
        return ids('Kapal')
      }
      return ids(sh)
    }
    return c.choices ?? undefined
  }

  const start = async (kind: 'draft' | 'aktif' | 'contoh' | 'kosong') => {
    if (kind === 'draft' && savedDraft) {
      setDraft(savedDraft)
      setStep(Math.max(1, savedDraft.step))
      return
    }
    setStartBusy(kind)
    try {
      let rows: WizardRows
      let label: string
      if (kind === 'kosong') {
        rows = emptyRows()
        label = 'kasus baru'
      } else {
        const c: Case | undefined = kind === 'aktif' ? caseData : CASES.find((x) => x.id === example)?.data
        if (!c) throw new Error('kasus contoh tidak tersedia')
        rows = await postWizardRows(c)
        // kasus baru: identitas rencana tidak diwarisi dari kasus sumber (mis. `k15-excel` K15)
        rows = { ...rows, parameters: { ...rows.parameters, ...PLAN_DEFAULT } }
        label = c.meta.name
      }
      setDraft({ rows, answers: {}, step: 1, label, saved: new Date().toISOString() })
      setRes(null)
      setTried(false)
      setStep(1)
    } catch (e) {
      setSchemaErr(`Isian awal tidak bisa dibuat: ${e instanceof Error ? e.message : String(e)} (API aktif?)`)
    } finally {
      setStartBusy(null)
    }
  }

  const answer = (q: TemplateQuestion, v: unknown) => {
    const i = q.row ? q.row - FIRST_ROW : -1
    if (q.row && !empty(v) && rowsOf(q.sheet)[i]) {
      setRowsOf(q.sheet, rowsOf(q.sheet).map((r, j) => (j === i ? { ...r, [q.key]: v } : r)))
    } else {
      // "biarkan kosong" (disarankan) atau jawaban non-sel (plan!alat!<terminal>): dicatat sebagai jawaban
      setDraft((d) => (d ? { ...d, answers: { ...d.answers, [q.id]: v } } : d))
    }
  }
  const jump = (sheet: string) => {
    const k = STEPS.findIndex((s) => (s.sheets as readonly string[]).includes(sheet))
    if (k > 0) setStep(k)
  }

  const cur = STEPS[step]
  const errs: Record<string, Map<string, string>> = {}
  for (const sh of [FLOW, 'Pelabuhan', 'Kapal', 'Alat BM', 'Fase']) errs[sh] = localErrors(sh, rowsOf(sh), sheetCols(sh))
  const metaErr = cur.id === 'kawasan' ? META_REQUIRED.filter((p) => empty(draft?.rows.parameters?.[p])) : []
  const stepErrCount = cur.id === 'kawasan' ? metaErr.length + errs.Fase.size : cur.id === 'muatan' ? errs[FLOW].size + (rowsOf(FLOW).length ? 0 : 1) : cur.id === 'pelabuhan' ? errs.Pelabuhan.size + (rowsOf('Pelabuhan').length ? 0 : 1) : cur.id === 'kapal' ? errs.Kapal.size + (rowsOf('Kapal').length ? 0 : 1) : cur.id === 'alat' ? errs['Alat BM'].size + (rowsOf('Alat BM').length ? 0 : 1) : 0
  const next = () => {
    setTried(true)
    if (stepErrCount) return
    setTried(false)
    setStep((s) => Math.min(STEPS.length - 1, s + 1))
  }
  const finish = () => {
    if (!res?.case) return
    openCase(res.case)
    setOpen(false)
    setScreen(1)
    if (useSession.getState().me) void useSession.getState().saveNew('wizard') // mode multi: langsung ke ruang kerja
  }
  const runSolve = async () => {
    if (!res?.case) return
    const ac = new AbortController()
    solveAbort.current = ac
    const forDraft = draft
    const t0 = Date.now()
    setNow(t0)
    setSolve({ status: 'running', t0 })
    try {
      const c = res.case
      const r = await runHeavy<WizardSolveResult>('solve', { case: c, time_limit: timeLimit }, () => postWizardSolve(c, timeLimit, ac.signal), ac.signal)
      setSolve({ status: 'ok', r, draft: forDraft })
      setStep(stepIdx('rangkuman'))
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') setSolve({ status: 'idle' })
      else setSolve({ status: 'error', msg: e instanceof Error ? e.message : String(e) })
    }
  }
  // hasil Solve hanya berlaku untuk isian yang sama (isian berubah → basi, harus dijalankan ulang)
  const solveOk = solve.status === 'ok' && solve.draft === draft ? solve : null
  const solved = solveOk?.r.case ?? null
  const openSolved = () => {
    if (!solved) return
    openCase(solved)
    setOpen(false)
    setScreen(9)
    if (useSession.getState().me) void useSession.getState().saveNew('wizard')
  }
  const exportSolved = async (kind: 'json' | 'xlsx') => {
    if (!solved) return
    const id = solved.meta.id || 'kasus'
    if (kind === 'json') {
      saveBlob(new Blob([JSON.stringify(solved, null, 2)], { type: 'application/json' }), `${id}_wizard_${today()}.json`)
      return
    }
    setExporting(true)
    try {
      saveBlob(await postTemplateExport({ case: solved, label: 'wizard' }), `${id}_wizard_template_${today()}.xlsx`)
    } finally {
      setExporting(false)
    }
  }

  const shipSel = new Set(ids('Kapal'))
  const eqSel = new Set(ids('Alat BM'))
  const toggleLib = (sheet: string, sel: Set<string>) => (it: LibraryItem) => {
    const id = String(it.row.id)
    setRowsOf(sheet, sel.has(id) ? rowsOf(sheet).filter((r) => r.id !== id) : [...rowsOf(sheet), { ...it.row }])
  }
  const shipTypes = [...new Set((schema?.ships ?? []).map((it) => String(it.row.ship_type)))]
  const needTerms = (schema?.terminals ?? []).filter((t) => (t.cargo_forms as string[]).some((f) => forms.includes(f)))

  return (
    <div className="fixed inset-0 z-40 flex items-stretch justify-center bg-hitam/40 md:p-6">
      <div role="dialog" aria-modal="true" aria-labelledby="wz-judul" className="flex w-full max-w-[1120px] flex-col overflow-hidden bg-white shadow-[0_8px_32px_rgba(0,0,0,0.25)] md:rounded-kontrol md:border md:border-garis">
        <div className="flex flex-col gap-3 border-b border-garis px-4 pt-4 pb-3 md:px-6">
          <div className="flex items-center gap-3">
            <h2 id="wz-judul" ref={titleRef} tabIndex={-1} className="m-0 min-w-0 grow text-xl font-normal outline-none">Wizard kasus{draft ? <span className="text-abu"> · {String(draft.rows.parameters?.['meta.name'] || draft.label)}</span> : null}</h2>
            <span className="font-mono text-[13px] text-abu max-sm:hidden">draft tersimpan otomatis</span>
            <Button size="sm" variant="tipis" onClick={() => setOpen(false)}>Tutup</Button>
          </div>
          <ol className="m-0 flex list-none gap-1 overflow-x-auto p-0" aria-label="Langkah wizard">
            {STEPS.map((s, i) => (
              <li key={s.id}>
                <button type="button" aria-current={i === step ? 'step' : undefined} disabled={(!draft && i > 0) || (s.id === 'solve' && !res?.case) || (s.id === 'rangkuman' && !solveOk)} onClick={() => setStep(i)} className={`flex h-8 cursor-pointer items-center gap-1.5 rounded-kontrol border-0 px-2 text-[13px] whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-40 ${i === step ? 'bg-hitam text-white' : 'bg-permukaan text-hitam'}`}>
                  <span className="font-mono">{i}</span>{s.title}
                </button>
              </li>
            ))}
          </ol>
        </div>

        <div className="flex min-h-0 grow flex-col gap-4 overflow-y-auto px-4 py-4 md:px-6">
          <h3 ref={stepHead} tabIndex={-1} className="sr-only">Langkah {step}: {cur.title}</h3>
          {schemaErr && <span role="alert" className="text-[13px] text-merah">{schemaErr}</span>}
          {cur.id === 'mulai' && (
            <div className="flex flex-col gap-4">
              <p className="m-0 max-w-[720px] text-sm">Wizard menyusun kasus langkah demi langkah: kawasan & horizon, tenant & muatan, pelabuhan, kapal, alat B/M. Bagian yang tidak ditanyakan (terminal KEK, batimetri, tarif pelabuhan, TCH, harga satuan, penyimpanan) memakai <b>acuan {schema?.base_id.split('-')[0].toUpperCase() ?? 'K15'}</b> dan bisa diubah nanti di mode lengkap. Kasus aktif baru diganti saat Anda menekan <i>Buat kasus</i>.</p>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {savedDraft && (
                  <div className="flex flex-col gap-2 rounded-kontrol border border-hitam p-4">
                    <span className="text-base font-medium">Lanjutkan draft</span>
                    <Note>{String(savedDraft.rows.parameters?.['meta.name'] || savedDraft.label)} · disimpan {new Date(savedDraft.saved).toLocaleString('id-ID')}</Note>
                    <span><Button size="sm" variant="utama" onClick={() => void start('draft')}>Lanjutkan</Button></span>
                  </div>
                )}
                <div className="flex flex-col gap-2 rounded-kontrol border border-garis p-4">
                  <span className="text-base font-medium">Dari kasus aktif</span>
                  <Note>{caseData.meta.name} — isian terisi dari kasus yang sedang terbuka.</Note>
                  <span><Button size="sm" onClick={() => void start('aktif')} disabled={!!startBusy}>{startBusy === 'aktif' ? 'Menyiapkan…' : 'Mulai'}</Button></span>
                </div>
                <div className="flex flex-col gap-2 rounded-kontrol border border-garis p-4">
                  <span className="text-base font-medium">Dari kasus contoh</span>
                  <select aria-label="kasus contoh" value={example} onChange={(e) => setExample(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-sm text-hitam">
                    {CASES.filter((c) => c.data).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                  <span><Button size="sm" onClick={() => void start('contoh')} disabled={!!startBusy}>{startBusy === 'contoh' ? 'Menyiapkan…' : 'Mulai'}</Button></span>
                </div>
                <div className="flex flex-col gap-2 rounded-kontrol border border-garis p-4">
                  <span className="text-base font-medium">Kosong</span>
                  <Note>Tabel kosong; parameter bawaan acuan.</Note>
                  <span><Button size="sm" onClick={() => void start('kosong')} disabled={!!startBusy}>Mulai</Button></span>
                </div>
              </div>
              {savedDraft && <Note>Memulai dari pilihan lain mengganti draft yang tersimpan.</Note>}
            </div>
          )}

          {draft && schema && cur.id === 'kawasan' && (
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-1 gap-x-6 gap-y-2 md:grid-cols-2">
                {schema.parameters.map((p) => {
                  const v = draft.rows.parameters?.[p.path]
                  const has = p.path in (draft.rows.parameters ?? {})
                  const missing = tried && META_REQUIRED.includes(p.path) && empty(v)
                  const col: WizardColumn = { key: p.path, kind: typeof p.value === 'number' ? 'num' : 'str', unit: p.unit, desc: p.desc, required: !p.nullable }
                  return (
                    <label key={p.path} className="flex flex-col gap-1 text-[13px]">
                      <span>{PARAM_LABEL[p.path] ?? (p.desc || p.path)} <span className="font-mono text-abu">{p.path}{p.unit ? ` · ${p.unit}` : ''}</span>{META_REQUIRED.includes(p.path) && <span className="text-merah"> *</span>}</span>
                      <Cell col={col} value={has ? v : p.value} choices={p.choices ?? undefined} error={missing ? 'wajib diisi' : undefined} onChange={(x) => setParam(p.path, x)} label={p.path} />
                    </label>
                  )
                })}
              </div>
              <div className="flex flex-col gap-1.5">
                <span className="text-sm font-semibold">Fase horizon <span className="font-normal text-abu">(opsional — kosong = fase acuan)</span></span>
                <SheetTable sheet="Fase" cols={visibleCols('Fase')} rows={rowsOf('Fase')} setRows={(r) => setRowsOf('Fase', r)} choices={choices} errors={tried ? errs.Fase : new Map()} addLabel="Tambah fase" />
              </div>
              <EngineNotes sheets={cur.sheets} res={res} busy={busy} onAnswer={answer} />
            </div>
          )}

          {draft && schema && cur.id === 'muatan' && (
            <div className="flex flex-col gap-3">
              <Note>Satu baris = satu aliran muatan (flow). Tenant & komoditas dibentuk dari nama; pelabuhan diisi id dari langkah 3 (boleh diketik dulu). Mode volume <span className="font-mono">independent</span>: th mulai, volume awal/maks, pertumbuhan; <span className="font-mono">ratio</span>: flow acuan & rasio.</Note>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="tipis" onClick={() => setRowsOf(FLOW, rowsOf(FLOW).map((r) => (empty(r.id) && flowId(r) ? { ...r, id: flowId(r) } : r)))}>Isi id flow otomatis</Button>
              </div>
              <SheetTable sheet={FLOW} cols={visibleCols(FLOW)} rows={rowsOf(FLOW)} setRows={(r) => setRowsOf(FLOW, r)} choices={choices} errors={tried ? errs[FLOW] : new Map()} addLabel="Tambah flow" newRow={() => ({ direction: 'inbound', unit: 'ton', 'volume.mode': 'independent', 'volume.start_year': 1 })} />
              <EngineNotes sheets={cur.sheets} res={res} busy={busy} onAnswer={answer} />
            </div>
          )}

          {draft && schema && cur.id === 'pelabuhan' && (
            <div className="flex flex-col gap-3">
              <Note>Pelabuhan asal (inbound) / tujuan (outbound). Jarak ke kawasan membentuk rute bolak-balik otomatis. Pelabuhan dirujuk flow: {[...new Set(rowsOf(FLOW).map((r) => r.port_id).filter(Boolean))].join(', ') || '–'}.</Note>
              <div className="flex flex-wrap gap-2">
                {[...new Set(rowsOf(FLOW).map((r) => r.port_id).filter((x): x is string => typeof x === 'string' && x !== ''))].filter((p) => !ids('Pelabuhan').includes(p)).map((p) => (
                  <Button key={p} size="sm" variant="tipis" onClick={() => setRowsOf('Pelabuhan', [...rowsOf('Pelabuhan'), { id: p, name: p, kind: 'domestic', 'productivity.mode': 'total', 'productivity.unit': 't/h', berth_type: 'beton' }])}>Tambah {p}</Button>
                ))}
              </div>
              <SheetTable sheet="Pelabuhan" cols={visibleCols('Pelabuhan')} rows={rowsOf('Pelabuhan')} setRows={(r) => setRowsOf('Pelabuhan', r)} choices={choices} errors={tried ? errs.Pelabuhan : new Map()} addLabel="Tambah pelabuhan" newRow={() => ({ kind: 'domestic', 'productivity.mode': 'total', 'productivity.unit': 't/h', berth_type: 'beton' })} />
              <EngineNotes sheets={cur.sheets} res={res} busy={busy} onAnswer={answer} />
            </div>
          )}

          {draft && schema && cur.id === 'kapal' && (
            <div className="flex flex-col gap-3">
              <Note>Centang kandidat dari pustaka kasus contoh (K15, K21, K24) atau tambah kapal sendiri. Optimasi memilih di antara kandidat ini; kapal rencana per flow diisi di langkah 2.</Note>
              <Library items={schema.ships} selected={shipSel} toggle={toggleLib('Kapal', shipSel)} describe={(r) => `${String(r.ship_type)} · ${num(Number(r.dwt_t))} DWT`} filterKey="ship_type" filters={shipTypes} />
              <SheetTable sheet="Kapal" cols={visibleCols('Kapal')} rows={rowsOf('Kapal')} setRows={(r) => setRowsOf('Kapal', r)} choices={choices} errors={tried ? errs.Kapal : new Map()} addLabel="Tambah kapal sendiri" />
              <EngineNotes sheets={cur.sheets} res={res} busy={busy} onAnswer={answer} />
            </div>
          )}

          {draft && schema && cur.id === 'alat' && (
            <div className="flex flex-col gap-3">
              <Note>Terminal KEK memakai acuan: {schema.terminals.map((t) => `${String(t.id)} (${(t.cargo_forms as string[]).join(', ')})`).join(' · ')}. Terminal yang dipakai flow: {needTerms.map((t) => String(t.id)).join(', ') || '–'} — tiap terminal perlu minimal satu alat dengan produktivitas bentuk muatannya.</Note>
              <Library items={schema.equipment} selected={eqSel} toggle={toggleLib('Alat BM', eqSel)} describe={(r) => `${String(r.terminal_id)} · ${String(r.kind)}`} filterKey="terminal_id" filters={schema.terminals.map((t) => String(t.id))} />
              <SheetTable sheet="Alat BM" cols={visibleCols('Alat BM')} rows={rowsOf('Alat BM')} setRows={(r) => setRowsOf('Alat BM', r)} choices={choices} errors={tried ? errs['Alat BM'] : new Map()} addLabel="Tambah alat sendiri" />
              <EngineNotes sheets={cur.sheets} res={res} busy={busy} onAnswer={answer} />
            </div>
          )}

          {draft && cur.id === 'periksa' && (
            <div className="flex flex-col gap-3">
              {busy && !res && <Note>Engine membentuk kasus…</Note>}
              {res?.case ? (
                <div className="flex flex-col gap-2 rounded-kontrol border border-hitam p-4">
                  <span className="flex items-center gap-2 text-base font-medium">Kasus siap <Badge kind="dihitung">divalidasi engine</Badge></span>
                  <span className="font-mono text-[13px]">{res.case.tenants.length} tenant · {res.case.flows.length} flow · {res.case.ports.length} pelabuhan · {res.case.routes.length} rute · {res.case.ships.length} kapal · {res.case.equipment.length} alat · horizon {res.case.horizon.years} th</span>
                  {res.warnings.map((w, i) => <span key={i} className="text-[13px] text-abu">{w}</span>)}
                  <Note>Bagian yang tidak ada di isian (mis. terminal, batimetri, tarif, TCH) memakai acuan; flow tanpa kapal rencana dihitung setelah optimasi. Lanjut ke <b>Solve</b> untuk menghitung dan mengoptimasi kapal, alat, dan mode perairan; atau langsung buka kasus di mode lengkap.</Note>
                </div>
              ) : (
                <Note>{busy ? 'Engine memeriksa isian…' : 'Lengkapi catatan di bawah; kasus dibuat setelah tidak ada galat dan data wajib terisi.'}</Note>
              )}
              <EngineNotes sheets={[]} res={res} busy={busy} onAnswer={answer} onJump={jump} />
            </div>
          )}

          {draft && cur.id === 'solve' && (
            <div className="flex flex-col gap-4">
              <p className="m-0 max-w-[720px] text-sm">Solve menghitung rencana isian (bila lengkap), lalu mengoptimasi kapal per flow, alat per terminal, dan mode perairan dengan MILP (objektif NPV biaya total), kemudian menghitung ulang rencana optimum untuk rangkuman.</p>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-[13px]">
                  Batas waktu optimasi
                  <select value={timeLimit} onChange={(e) => setTimeLimit(Number(e.target.value))} disabled={solve.status === 'running'} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam">
                    {TIME_LIMITS.map((t) => <option key={t} value={t}>{t} s</option>)}
                  </select>
                </label>
                {solve.status === 'running' ? (
                  <Button onClick={() => solveAbort.current?.abort()}>Batal</Button>
                ) : (
                  <Button variant="utama" onClick={() => void runSolve()} disabled={!res?.case || busy}>{solveOk ? 'Jalankan ulang' : 'Jalankan Solve'}</Button>
                )}
              </div>
              <div role="status" aria-live="polite" className="flex flex-col gap-1.5">
                {solve.status === 'running' && (
                  <>
                    <span className="text-sm">{job?.status === 'queued' ? <>Menunggu antrean server — posisi <span className="font-mono">{job.position ?? '–'}</span></> : <>Mengoptimasi… <span className="font-mono">{num((job?.seconds ?? (now - solve.t0) / 1000), 0)} s</span> / batas {timeLimit} s</>}</span>
                    <span className="block h-1.5 w-full max-w-[480px] overflow-hidden rounded-kontrol bg-permukaan"><span className="block h-full bg-hitam transition-[width]" style={{ width: `${Math.min(100, ((now - solve.t0) / 1000 / timeLimit) * 100)}%` }} /></span>
                    <Note>Tahap: hitung rencana isian → prakalkulasi kandidat → MILP HiGHS → hitung ulang rencana optimum. Batal menghentikan tunggu di browser; server tetap menyelesaikan pemecahan sampai batas waktu.</Note>
                  </>
                )}
                {solve.status === 'error' && <span className="text-[13px] text-merah">Solve gagal: {solve.msg}</span>}
                {solve.status === 'ok' && !solveOk && <span className="text-[13px] text-merah">Isian berubah sejak Solve terakhir — jalankan ulang.</span>}
                {solveOk && <span className="text-[13px]">Selesai dalam {num(solveOk.r.seconds, solveOk.r.seconds < 1 ? 2 : 1)} s — lihat <button type="button" onClick={() => setStep(stepIdx('rangkuman'))} className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">rangkuman</button>.</span>}
              </div>
              {!res?.case && <Note>Kasus belum siap — selesaikan catatan di langkah Periksa.</Note>}
            </div>
          )}

          {draft && cur.id === 'rangkuman' && (solveOk ? <Summary r={solveOk.r} /> : <Note>Belum ada hasil Solve untuk isian ini.</Note>)}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-garis px-4 py-3 md:px-6">
          {tried && stepErrCount > 0 && <span role="status" className="grow text-[13px] text-merah">{stepErrCount} isian perlu dilengkapi di langkah ini{metaErr.length ? ` (${metaErr.join(', ')})` : ''}</span>}
          <span className="grow" />
          {step > 0 && <Button variant="tipis" onClick={() => setStep((s) => Math.max(0, s - 1))}>Kembali</Button>}
          {step > 0 && step < stepIdx('periksa') && <Button variant="utama" onClick={next}>Lanjut</Button>}
          {cur.id === 'periksa' && <Button variant="tipis" onClick={finish} disabled={!res?.case || busy}>Buat kasus & buka</Button>}
          {cur.id === 'periksa' && <Button variant="utama" onClick={() => setStep(stepIdx('solve'))} disabled={!res?.case || busy}>Lanjut ke Solve</Button>}
          {cur.id === 'solve' && <Button variant="utama" onClick={() => setStep(stepIdx('rangkuman'))} disabled={!solveOk}>Lihat rangkuman</Button>}
          {cur.id === 'rangkuman' && (
            <>
              <Button variant="tipis" onClick={() => void exportSolved('json')} disabled={!solved}>Export JSON</Button>
              <Button variant="tipis" onClick={() => void exportSolved('xlsx')} disabled={!solved || exporting}>{exporting ? 'Menyiapkan…' : 'Export template Excel'}</Button>
              <Button variant="utama" onClick={openSolved} disabled={!solved}>Buka di mode lengkap</Button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
