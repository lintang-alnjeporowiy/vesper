import { useMemo, useState } from 'react'
import type { Kpi, Override, Plan, Scenario, ScenarioResult, SensParam } from '../api/case'
import { C, TornadoSigned } from '../charts/charts'
import { Badge, Button, EditText, Legend, Note, PH, ScreenHeader, Section, Split, Table, Tabs } from '../components/ui'
import { ReportPrint, SummaryBlockTable } from '../components/Report'
import { Tv } from '../components/trace'
import { num } from '../lib/format'
import { exportFile, exportJson, exportName, exportTemplate, useReport } from '../lib/report'
import { usePlanner } from '../store'

const BLOCK_TAB: Record<string, string> = { identitas: 'Identitas', tambatan: 'Tambatan', throughput: 'Muatan', penyimpanan: 'Lapangan', armada: 'Armada', pelayaran: 'Pelayaran', perairan: 'Perairan', investasi: 'Investasi', biaya: 'Biaya & NPV' }
type ExportId = 'xlsx' | 'pdf' | 'json' | 'trace' | 'template'
const EXPORTS: { id: ExportId; title: string; desc: string; button: string; api: boolean }[] = [
  { id: 'xlsx', title: 'Excel (.xlsx)', desc: 'Rangkuman per fase, Armada, Biaya, Investasi per tahun, Skenario & tornado, Asumsi & audit (A1–A34), Jejak — nilai, bukan rumus', button: 'Export Excel', api: true },
  { id: 'pdf', title: 'PDF ringkas (±4 halaman)', desc: 'Cetak browser → "Save as PDF": rangkuman, KPI skenario, tornado, asumsi kunci', button: 'Cetak / PDF', api: true },
  { id: 'template', title: 'Template input Excel', desc: 'Data kasus kerja dalam template standar Vesper (tenant, muatan, pelabuhan, kapal, alat, terminal, parameter) — edit di Excel lalu import lagi di layar 0', button: 'Export template', api: false },
  { id: 'json', title: 'File kasus JSON', desc: 'Kasus kerja dengan rencana manual (plans[0]) dan skenario; bisa di-import lagi di layar 0', button: 'Export JSON', api: false },
  { id: 'trace', title: 'Jejak perhitungan (CSV)', desc: 'Semua variabel × kunci × tahun + satuan, §, ref Excel, audit (UTF-8, koma)', button: 'Export CSV', api: true },
]
const MODE_LABEL: Record<string, string> = { trestle: 'trestle penuh', mixed: 'trestle + keruk', dredge: 'keruk penuh' }
const T = (v: number | undefined) => (v == null ? '–' : `Rp ${num(v / 1e12, 3)} T`)
const M = (v: number | undefined) => (v == null ? '–' : Math.abs(v) >= 1e12 ? `Rp ${num(v / 1e12, 2)} T` : `Rp ${num(v / 1e9, 1)} M`)

/** Preset override (sama dengan parameter tornado bawaan engine). */
const RAW_PRESETS: { label: string; ov: Omit<Override, 'refs'>[] }[] = [
  { label: 'HSD +20 %', ov: [{ path: 'params.fuels[HSD].price_rp_per_l', mode: 'scale', value: 1.2, label: 'HSD +20 %' }] },
  { label: 'Kurs +10 %', ov: [{ path: 'params.usd_rate', mode: 'scale', value: 1.1, label: 'Kurs +10 %' }] },
  { label: 'Growth +1 pp', ov: [{ path: 'flows[*].volume.growth_rate', mode: 'add', value: 0.01, label: 'Growth +1 pp' }] },
  { label: 'Discount rate 12 %', ov: [{ path: 'params.discount_rate', mode: 'set', value: 0.12, label: 'Discount rate 12 %' }] },
  { label: 'BOR maks 0,6', ov: [{ path: 'params.bor_max', mode: 'set', value: 0.6, label: 'BOR maks 0,6' }] },
  { label: 'Harga investasi +20 %', ov: [{ path: 'unit_prices[*].price_rp', mode: 'scale', value: 1.2, label: 'Harga investasi +20 %' }, { path: 'equipment[*].price_usd', mode: 'scale', value: 1.2, label: 'Harga alat +20 %' }] },
  { label: 'Override kosong', ov: [{ path: 'params.', mode: 'set', value: 0, label: 'baru' }] },
]
const PRESETS: { label: string; ov: Override[] }[] = RAW_PRESETS.map((p) => ({ label: p.label, ov: p.ov.map((o) => ({ refs: {}, ...o })) }))

type Row = { key: string; label: string; v: string; get: (k: Kpi) => number | string | undefined; fmt: (x: number) => string; cost?: boolean }
const KPI_ROWS: Row[] = [
  { key: 'npv', label: 'NPV biaya total', v: 'obj.npv', get: (k) => k.npv, fmt: (x) => T(x), cost: true },
  { key: 'tc', label: 'Σ TC 20 th (nominal)', v: 'agg.tc', get: (k) => k.tc_total, fmt: M, cost: true },
  { key: 'at', label: 'Anuitas Rp/t', v: 'agg.annuity', get: (k) => k.annuity.ton, fmt: (x) => `Rp ${num(x / 1e3, 0)} rb/t`, cost: true },
  { key: 'ae', label: 'Anuitas Rp/TEU', v: 'agg.annuity', get: (k) => k.annuity.TEU, fmt: (x) => `Rp ${num(x / 1e6, 2)} jt/TEU`, cost: true },
  { key: 'lt', label: 'Levelized Rp/t', v: 'agg.lcu', get: (k) => k.lcu.ton, fmt: (x) => `Rp ${num(x / 1e3, 0)} rb/t`, cost: true },
  { key: 'le', label: 'Levelized Rp/TEU', v: 'agg.lcu', get: (k) => k.lcu.TEU, fmt: (x) => `Rp ${num(x / 1e6, 2)} jt/TEU`, cost: true },
  { key: 'ii', label: 'Investasi awal (sebelum th 1)', v: 'invest.total', get: (k) => k.invest_initial, fmt: M, cost: true },
  { key: 'it', label: 'Investasi total (nominal)', v: 'invest.total', get: (k) => k.invest_total, fmt: M, cost: true },
  { key: 'cap', label: 'Σ beban modal', v: 'agg.capital', get: (k) => k.capital_total, fmt: M, cost: true },
  { key: 'idle', label: 'Σ kapasitas menganggur', v: 'agg.idle', get: (k) => k.idle_total, fmt: M, cost: true },
  { key: 'ships', label: 'Total kapal tahun terakhir', v: 'voyage.n_ship', get: (k) => k.ships_end, fmt: (x) => num(x) },
  { key: 'berth', label: 'Tambatan per terminal, th terakhir', v: 'terminal.n_berth', get: (k) => Object.entries(k.berths_end).map(([t, n]) => `${t} ${num(n)}`).join(' / '), fmt: String },
  { key: 'mode', label: 'Mode perairan', v: 'dv.waterside', get: (k) => MODE_LABEL[k.waterside_mode] ?? k.waterside_mode, fmt: String },
]

const uid = (list: Scenario[], base: string) => {
  let i = 1
  while (list.some((s) => s.id === `${base}${i}`)) i++
  return `${base}${i}`
}

export default function S11Skenario() {
  const { caseData: c, shipByFlow, shipByFlowPhase, optim, scen, sens, runScenarios, runSensitivity, setScenarios, loadScenario, restoreCase, activeScenario, scenarioPrev } = usePlanner()
  const list = useMemo(() => c.scenarios ?? [], [c.scenarios])
  const [sel, setSel] = useState<string | null>(list[0]?.id ?? null)
  const [baseCol, setBaseCol] = useState<string | null>(null)
  const [sensBase, setSensBase] = useState<string>('')
  const [params, setParams] = useState<SensParam[] | null>(null)
  const results = scen.status === 'ok' || scen.status === 'running' ? scen.response?.results ?? [] : []
  const baseId = baseCol ?? results.find((r) => r.id !== '__active__')?.id ?? results[0]?.id
  const baseRes = results.find((r) => r.id === baseId)
  const current = list.find((s) => s.id === sel)
  const report = useReport()
  const sum = report.summary
  const [blockId, setBlockId] = useState('tambatan')
  const block = sum?.blocks.find((b) => b.id === blockId) ?? sum?.blocks[0]
  const [busy, setBusy] = useState<ExportId | null>(null)
  const [expMsg, setExpMsg] = useState<string | null>(null)
  const run = async (id: ExportId) => {
    setExpMsg(null)
    if (id === 'pdf') return window.print()
    if (id === 'json') return exportJson()
    setBusy(id)
    try {
      await (id === 'template' ? exportTemplate() : exportFile(id))
    } catch (e) {
      setExpMsg(`Export gagal: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setBusy(null)
    }
  }

  const manualPlan = (): Plan | null => {
    const p = c.plans?.[0]
    return p ? { ...p, ship_by_flow: { ...shipByFlow }, ship_by_flow_phase: { ...shipByFlowPhase } } : null
  }
  const update = (id: string, patch: Partial<Scenario>, label: string) => setScenarios(list.map((s) => (s.id === id ? { ...s, ...patch } : s)), label)
  const add = (s: Scenario, label: string) => {
    setScenarios([...list, s], label)
    setSel(s.id)
  }
  const planSource = (s: Scenario) => (s.plan ? 'saved' : s.optimize ? 'optimize' : 'inherit')
  const setPlanSource = (s: Scenario, v: string) => {
    if (v === 'inherit') update(s.id, { plan: null, optimize: false }, `${s.name}: rencana diwarisi`)
    else if (v === 'optimize') update(s.id, { plan: null, optimize: true }, `${s.name}: optimasi ulang`)
    else update(s.id, { plan: manualPlan(), optimize: false }, `${s.name}: simpan rencana aktif`)
  }
  const setOv = (s: Scenario, i: number, patch: Partial<Override>) => update(s.id, { overrides: (s.overrides ?? []).map((o, j) => (j === i ? { ...o, ...patch } : o)) }, `${s.name}: override`)

  const sensParams = params ?? sens.response?.defaults ?? null
  const tornado = (sens.status === 'ok' ? sens.response?.rows ?? [] : []).map((r) => ({
    label: r.label,
    low: r.delta_low_pct?.npv ?? null,
    high: r.delta_high_pct?.npv ?? null,
    lowLabel: `${num(r.low, 2)}${r.unit ? ` ${r.unit}` : ''}`,
    highLabel: `${num(r.high, 2)}${r.unit ? ` ${r.unit}` : ''}`,
    error: r.error,
  }))
  const pct = (a: number, b: number) => (b ? (a / b - 1) * 100 : 0)
  const cell = (row: Row, r: ScenarioResult) => {
    const v = r.kpi ? row.get(r.kpi) : undefined
    if (v === undefined || v === null) return <span className="font-mono text-abu">–</span>
    const bv = baseRes?.kpi ? row.get(baseRes.kpi) : undefined
    const text = typeof v === 'number' ? row.fmt(v) : v
    let badge = null
    if (typeof v === 'number' && typeof bv === 'number' && r.id !== baseId && Math.abs(v - bv) > Math.abs(bv) * 1e-9) {
      const d = row.cost ? pct(v, bv) : v - bv
      badge = <Badge kind={row.cost ? (d < 0 ? 'baik' : 'buruk') : 'aktif'}>{row.cost ? `${d > 0 ? '+' : '−'}${num(Math.abs(d), 2)} %` : `${d > 0 ? '+' : '−'}${num(Math.abs(d))}`}</Badge>
    }
    return (
      <span className="flex items-center gap-1.5">
        <Tv v={row.key === 'npv' ? 'scn.kpi' : row.v} ctx={{ flow: r.id }} className={typeof v === 'number' ? 'font-mono' : ''}>{text}</Tv>
        {badge}
      </span>
    )
  }

  return (
    <>
      <div className="contents print:hidden">
      <ScreenHeader
        step={11}
        kind="hasil"
        title="Skenario & laporan"
        lead="Bandingkan skenario berdampingan, lihat parameter mana yang paling menggeser biaya, lalu ekspor rangkuman."
        badge={scen.status === 'ok' ? <Badge kind="dihitung">dihitung</Badge> : <PH>{scen.status === 'running' ? 'menghitung…' : 'belum dihitung'}</PH>}
        actions={
          <>
            <Button disabled={!sum} onClick={() => void run('pdf')}>Export PDF</Button>
            <Button variant="utama" disabled={!sum || busy !== null} onClick={() => void run('xlsx')}>{busy === 'xlsx' ? 'Menyiapkan…' : 'Export Excel'}</Button>
          </>
        }
      />

      <Section
        title="Skenario kasus"
        aside={
          <span className="flex items-center gap-2">
            <Button size="sm" onClick={() => add({ id: uid(list, 'manual'), name: 'Rencana manual', base: null, overrides: [], plan: manualPlan(), optimize: false, refs: {} }, 'Tambah skenario dari kasus aktif')}>+ dari kasus aktif</Button>
            <Button size="sm" disabled={!optim.result?.plan} onClick={() => {
              const p = optim.result?.plan
              const ref = c.plans?.[0]
              if (p && ref) add({ id: uid(list, 'opt'), name: 'Hasil optimasi', base: null, overrides: [], plan: { ...ref, ship_by_flow: p.ship_by_flow, ship_by_flow_phase: p.ship_by_flow_phase ?? {}, equipment_by_terminal: p.equipment_by_terminal, waterside_mode: p.waterside_mode }, optimize: false, refs: {} }, 'Tambah skenario dari hasil optimasi')
            }}>+ dari hasil optimasi</Button>
          </span>
        }
      >
        <Table
          rowKey={(s) => s.id}
          rows={list}
          selected={(s) => s.id === sel}
          onRowClick={(s) => setSel(s.id)}
          columns={[
            { key: 'n', head: <Tv v="in.scenario">Nama</Tv>, width: 220, input: true, render: (s) => <EditText value={s.name} label={`Nama skenario ${s.id}`} onChange={(v) => update(s.id, { name: v || s.id }, `Nama skenario ${s.id}`)} /> },
            { key: 'b', head: 'Basis', width: 170, render: (s) => (
              <select aria-label={`Basis ${s.id}`} value={s.base ?? ''} onChange={(e) => update(s.id, { base: e.target.value || null }, `${s.name}: basis`)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px]">
                <option value="">kasus</option>
                {list.filter((o) => o.id !== s.id).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            ) },
            { key: 'p', head: 'Rencana', width: 190, render: (s) => (
              <select aria-label={`Rencana ${s.id}`} value={planSource(s)} onChange={(e) => setPlanSource(s, e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px]">
                <option value="inherit">{s.base ? 'warisi basis' : 'rencana kasus'}</option>
                <option value="optimize">optimasi ulang (±4 s)</option>
                <option value="saved">{s.plan ? 'rencana tersimpan' : 'simpan rencana aktif'}</option>
              </select>
            ) },
            { key: 'o', head: 'Override', width: 260, render: (s) => <span className="text-[13px] text-abu">{(s.overrides ?? []).map((o) => o.label ?? o.path).join(' · ') || '–'}</span> },
            { key: 'a', head: '', render: (s) => (
              <span className="flex gap-1.5">
                <Button size="sm" variant="tipis" onClick={() => add({ ...s, id: uid(list, `${s.id}_`), name: `${s.name} (salinan)` }, `Duplikat skenario ${s.name}`)}>Duplikat</Button>
                <Button size="sm" variant="tipis" disabled={list.some((o) => o.base === s.id)} onClick={() => setScenarios(list.filter((o) => o.id !== s.id), `Hapus skenario ${s.name}`)}>Hapus</Button>
              </span>
            ) },
          ]}
        />
        {current && (
          <div className="flex w-full flex-col gap-2 rounded-kontrol bg-permukaan p-4">
            <span className="flex items-center gap-2">
              <span className="grow text-sm font-medium">Override · {current.name}</span>
              <select aria-label="Tambah override" value="" onChange={(e) => {
                const pr = PRESETS.find((p) => p.label === e.target.value)
                if (pr) update(current.id, { overrides: [...(current.overrides ?? []), ...pr.ov] }, `${current.name}: tambah ${pr.label}`)
              }} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px]">
                <option value="">+ tambah override…</option>
                {PRESETS.map((p) => <option key={p.label} value={p.label}>{p.label}</option>)}
              </select>
            </span>
            {(current.overrides ?? []).length === 0 && <Note>Tanpa override: parameter sama dengan {current.base ? 'basis' : 'kasus'}.</Note>}
            {(current.overrides ?? []).map((o, i) => (
              <span key={i} className="flex items-center gap-2">
                <span className="w-[170px]"><EditText value={o.label ?? ''} label="Label override" placeholder="label" onChange={(v) => setOv(current, i, { label: v })} /></span>
                <span className="grow"><EditText mono value={o.path} label="Jalur override" onChange={(v) => setOv(current, i, { path: v ?? '' })} /></span>
                <select aria-label="Mode override" value={o.mode ?? 'set'} onChange={(e) => setOv(current, i, { mode: e.target.value as Override['mode'] })} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px]">
                  <option value="set">set =</option>
                  <option value="scale">scale ×</option>
                  <option value="add">add +</option>
                </select>
                <span className="w-[110px]"><EditText mono value={String(o.value ?? '')} label="Nilai override" onChange={(v) => setOv(current, i, { value: v !== null && v.trim() !== '' && !Number.isNaN(Number(v)) ? Number(v) : v })} /></span>
                <Button size="sm" variant="tipis" onClick={() => update(current.id, { overrides: (current.overrides ?? []).filter((_, j) => j !== i) }, `${current.name}: hapus override`)}>×</Button>
              </span>
            ))}
            <Note>Jalur = field di kasus dipisah titik; elemen list dipilih dengan [id] / [kode] / [indeks] / [*] (semua), mis. <span className="font-mono">params.fuels[HSD].price_rp_per_l</span>. scale = × nilai, add = + nilai. Kasus hasil divalidasi engine.</Note>
          </div>
        )}
      </Section>

      <Section
        title="Perbandingan skenario"
        aside={
          <span className="flex items-center gap-2">
            {activeScenario && <span className="text-[13px] text-abu">kasus aktif = skenario {activeScenario.name}</span>}
            {scenarioPrev && <Button size="sm" variant="garis" onClick={restoreCase}>Kembali ke kasus</Button>}
            <Button size="sm" variant="utama" onClick={() => void runScenarios()} disabled={scen.status === 'running'}>{scen.status === 'running' ? 'Menghitung…' : 'Hitung skenario'}</Button>
          </span>
        }
      >
        {results.length ? (
          <div className="w-full overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-hitam text-left align-top">
                  <th className="w-[236px] py-2 text-[13px] font-medium text-abu">Indikator</th>
                  {results.map((r) => (
                    <th key={r.id} className="py-2 pr-3 font-normal">
                      <span className="block text-[13px] font-medium">{r.name}</span>
                      <span className="block text-[13px] text-abu">{r.id === '__active__' ? 'rencana manual' : r.optimized ? 'optimasi ulang' : r.base ? `basis ${results.find((x) => x.id === r.base)?.name ?? r.base}` : 'kasus'}</span>
                      <span className="flex items-center gap-2 pt-1">
                        <label className="flex cursor-pointer items-center gap-1 text-[13px] text-abu"><input type="radio" name="baseline" checked={r.id === baseId} onChange={() => setBaseCol(r.id)} className="h-3.5 w-3.5 accent-hitam" />baseline</label>
                        {r.ok && r.id !== '__active__' && <Button size="sm" variant="tipis" onClick={() => loadScenario(r)}>Muat</Button>}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {KPI_ROWS.map((row) => (
                  <tr key={row.key} className="border-b border-garis">
                    <td className="py-2.5">{row.label}</td>
                    {results.map((r) => <td key={r.id} className="py-2.5 pr-3">{r.ok ? cell(row, r) : row.key === 'npv' ? <span className="text-[13px] text-merah">{r.error}</span> : null}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Note>{scen.status === 'offline' ? 'API tidak aktif.' : scen.status === 'error' ? `Engine menolak: ${scen.error}` : 'Klik Hitung skenario. Skenario dengan optimasi ulang menjalankan MILP (±4 s).'}</Note>
        )}
        <Note>
          KPI = calculate() atas kasus + override skenario dengan rencana skenario (<Tv v="scn.kpi">KPI skenario</Tv>). Badge = selisih terhadap kolom baseline (biaya: %, hijau = lebih murah). Muat = tulis parameter & rencana skenario ke kasus aktif (input berubah tercatat; layar 1–10 ikut
          terhitung ulang).{scen.response ? ` Waktu ${num(scen.response.seconds, 1)} s.` : ''}
        </Note>
      </Section>

      <Section title="Sensitivitas NPV biaya total" aside={<span className="flex items-center gap-3"><Legend items={[{ color: C.hijau, label: 'NPV turun' }, { color: C.merah, label: 'NPV naik' }]} />{sens.status === 'ok' ? <Badge kind="dihitung">dihitung · rencana dikunci</Badge> : <PH>{sens.status === 'running' ? 'menghitung…' : 'belum dihitung'}</PH>}</span>}>
        <span className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-abu">Basis</span>
          <select aria-label="Basis sensitivitas" value={sensBase} onChange={(e) => setSensBase(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px]">
            <option value="">kasus aktif (rencana manual)</option>
            {list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <Button size="sm" variant="utama" onClick={() => void runSensitivity(sensBase || null, params)} disabled={sens.status === 'running'}>{sens.status === 'running' ? 'Menghitung…' : 'Hitung sensitivitas'}</Button>
          {sens.response && <span className="font-mono text-[13px] text-abu">NPV basis {T(sens.response.base_kpi.npv ?? undefined)} · {num(sens.response.seconds, 2)} s</span>}
        </span>
        {tornado.length > 0 ? <Tv v="sens.tornado" block><TornadoSigned rows={tornado} /></Tv> : <Note>{sens.status === 'error' || sens.status === 'offline' ? sens.error : 'Hitung sensitivitas untuk melihat parameter yang paling menggeser NPV.'}</Note>}
        {sensParams && (
          <Split
            left={
              <div className="flex flex-col gap-1.5">
                <span className="text-[13px] font-medium text-abu">Rentang parameter (bisa diedit, lalu hitung ulang)</span>
                {sensParams.map((p, i) => (
                  <span key={p.id} className="flex items-center gap-2 text-[13px]">
                    <span className="grow">{p.label}</span>
                    <span className="font-mono text-abu">{p.mode}</span>
                    <span className="w-[72px]"><EditText mono value={String(p.low)} label={`Bawah ${p.label}`} onChange={(v) => setParams(sensParams.map((q, j) => (j === i ? { ...q, low: Number(v) } : q)))} /></span>
                    <span className="w-[72px]"><EditText mono value={String(p.high)} label={`Atas ${p.label}`} onChange={(v) => setParams(sensParams.map((q, j) => (j === i ? { ...q, high: Number(v) } : q)))} /></span>
                  </span>
                ))}
                {params && <span><Button size="sm" variant="tipis" onClick={() => setParams(null)}>Kembalikan rentang bawaan</Button></span>}
              </div>
            }
            right={<Note>Rencana (kapal, alat, mode) skenario basis dikunci di setiap titik, jadi tornado menunjukkan dampak parameter pada rencana yang sama; optimasi ulang per skenario tersedia di tabel skenario. Discount rate: nilai set, bukan faktor.</Note>}
          />
        )}
      </Section>

      <Section
        title="Rangkuman per fase"
        aside={report.status === 'ok' ? <Badge kind="dihitung">dihitung</Badge> : <PH>{report.status === 'loading' ? 'memuat…' : report.status === 'offline' ? 'API mati' : 'placeholder'}</PH>}
      >
        {sum ? (
          <>
            <div className="w-full overflow-x-auto">
              <Tabs items={sum.blocks.map((b) => ({ id: b.id, label: BLOCK_TAB[b.id] ?? b.title }))} value={block?.id ?? ''} onChange={setBlockId} />
            </div>
            {block && <div className="w-full overflow-x-auto"><SummaryBlockTable s={sum} block={block} /></div>}
            {block?.note && <Note>{block.note}</Note>}
            <Note>
              Susunan blok mengikuti sheet Rangkuman K15, isi dari engine (<Tv v="rpt.summary">rangkuman per fase</Tv>): kolom = fase kasus; nilai keadaan (tambatan, muatan, lapangan, kapal) = tahun terakhir fase, arus biaya &amp; investasi = Σ dalam fase. Klik angka untuk jejaknya.
              {sum.audit.length ? ` Selisih vs Excel: ${sum.audit.map((a) => a.id).join(', ')} (rincian di lembar Asumsi & audit).` : ''}
            </Note>
          </>
        ) : (
          <Note>{report.status === 'offline' ? 'API tidak aktif: rangkuman dihitung engine, jadi belum tersedia.' : report.status === 'error' ? `Engine menolak: ${report.error}` : 'Memuat rangkuman dari engine…'}</Note>
        )}
      </Section>

      <Section title="Export" aside={<span className="font-mono text-[13px] text-abu">{exportName('…')}</span>}>
        <div className="flex flex-col">
          {EXPORTS.map((x) => (
            <span key={x.id} className="flex items-center gap-3 border-b border-garis py-2.5">
              <span className="flex grow flex-col">
                <span className="text-sm">{x.title}</span>
                <span className="text-[13px] text-abu">{x.desc}</span>
              </span>
              <Button size="sm" variant={x.id === 'xlsx' ? 'utama' : 'garis'} disabled={(x.api && !sum) || busy !== null} onClick={() => void run(x.id)}>{busy === x.id ? 'Menyiapkan…' : x.button}</Button>
            </span>
          ))}
        </div>
        {expMsg && <Note>{expMsg}</Note>}
        <Note>
          {sum ? '' : 'Excel, PDF, dan jejak CSV dibuat dari hasil engine; aktif kembali saat API tersedia. '}
          Lembar Skenario & tornado ikut bila sudah dihitung di atas{scen.status === 'ok' || sens.status === 'ok' ? ` (sekarang: ${[scen.status === 'ok' ? 'skenario' : '', sens.status === 'ok' ? 'tornado' : ''].filter(Boolean).join(' + ')})` : ' (belum)'}. Nama file: id kasus, skenario yang dimuat (atau "kasus"), tanggal.
        </Note>
      </Section>
      </div>
      {sum && <ReportPrint s={sum} />}
    </>
  )
}
