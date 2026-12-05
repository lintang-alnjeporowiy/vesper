import { useMemo, useState } from 'react'
import type { OptimizeOptions, OptimizeResult } from '../api/case'
import { ConvergenceChart } from '../charts/charts'
import { Badge, Button, DefRow, Note, PH, ScreenHeader, Section, Split, Table, Tabs } from '../components/ui'
import { Tv } from '../components/trace'
import { rp } from '../lib/engine'
import { num } from '../lib/format'
import { usePlanner } from '../store'

type Mode = 'trestle' | 'mixed' | 'dredge'
const MODES: Mode[] = ['trestle', 'mixed', 'dredge']
const MODE_LABEL: Record<string, string> = { trestle: 'Trestle penuh', mixed: 'Trestle + keruk', dredge: 'Keruk penuh' }
const T = (v: number | null | undefined, d = 3) => (v == null ? '–' : `Rp ${num(v / 1e12, d)} T`)
type Named = { ships: { id: string; name: string }[]; equipment: { id: string; name: string }[] }
const nameOf = (list: { id: string; name: string }[], id: string | null | undefined) => list.find((s) => s.id === id)?.name ?? id ?? '–'
const M = (v: number | null | undefined) => (v == null ? '–' : `${v >= 0 ? '+' : '−'}Rp ${num(Math.abs(v) / 1e9, 1)} M`)

function Toggle({ on, onClick, label, disabled }: { on: boolean; onClick: () => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={onClick} className={`flex h-[18px] w-8 items-center rounded-full border-0 px-0.5 ${disabled ? 'cursor-default opacity-50' : 'cursor-pointer'} ${on ? 'justify-end bg-hitam' : 'justify-start bg-garis'}`}>
      <span className="h-3.5 w-3.5 rounded-full bg-white" />
    </button>
  )
}

function statusText(r: OptimizeResult) {
  if (r.proven) return r.gap != null && r.gap > 1e-9 ? `optimum terbukti dalam gap ${num(r.gap * 100, 3)} %` : 'optimum terbukti (gap 0 %)'
  if (!r.exact) return 'didekati (staging/eskalasi tidak linear) · dievaluasi ulang'
  return `belum terbukti · ${r.status}${r.gap != null ? ` · gap ${num(r.gap * 100, 2)} %` : ''}`
}

export default function S10Optimasi() {
  const { caseData: c, shipByFlow, optim, runOptimize, applySolution, restoreManual, setScreen } = usePlanner()
  const plan = c.plans?.[0]
  const [vars, setVars] = useState({ ship: true, equip: true, water: true, phased: false })
  const [modes, setModes] = useState<Record<Mode, boolean>>({ trestle: true, mixed: true, dredge: true })
  const [locked, setLocked] = useState<Record<string, boolean>>({})
  const [perMode, setPerMode] = useState(true)
  const shipName = (id: string | null | undefined) => nameOf((c as Named).ships, id)
  const r = optim.status === 'ok' ? optim.result : undefined
  const ex = r?.explain
  const [flowSel, setFlowSel] = useState(c.flows[0]?.id ?? '')

  const run = () => {
    const opts: Partial<OptimizeOptions> = { phased: vars.phased, per_mode: perMode }
    const fix: Record<string, string> = {}
    for (const f of c.flows) if (!vars.ship || locked[f.id]) fix[f.id] = shipByFlow[f.id]
    opts.fix_ships = fix
    if (!vars.equip) opts.fix_equipment = { ...(plan?.equipment_by_terminal ?? {}) }
    opts.modes = vars.water ? MODES.filter((m) => modes[m]) : [((plan?.waterside_mode ?? 'trestle') as Mode)]
    void runOptimize(opts)
  }

  const points = useMemo(() => {
    if (!r?.trace.length || r.npv == null) return []
    const fin = r.objective ?? r.npv
    return r.trace
      .filter((p) => p.bound != null && p.bound >= 0.97 * fin)
      .map((p) => ({ t: p.time, incumbent: p.incumbent == null ? null : p.incumbent / 1e12, bound: (p.bound as number) / 1e12 }))
  }, [r])

  const manual = optim.manual
  const rows = useMemo(() => {
    const sn = (id: string | null | undefined) => nameOf((c as Named).ships, id)
    const en = (id: string | null | undefined) => nameOf((c as Named).equipment, id)
    if (!r?.plan || !manual) return []
    const ph = r.plan.ship_by_flow_phase ?? {}
    const out: { what: string; manual: string; optimum: string; changed: boolean; binding: string }[] = []
    for (const f of c.flows) {
      const opt = ph[f.id] ? ph[f.id].map(sn).join(' → ') : sn(r.plan.ship_by_flow[f.id])
      const man = manual.shipByFlowPhase[f.id] ? manual.shipByFlowPhase[f.id].map(sn).join(' → ') : sn(manual.shipByFlow[f.id])
      const fe = ex?.flows.find((x) => x.flow_id === f.id)
      const g = fe?.cheaper_infeasible[0]
      out.push({ what: f.id, manual: man, optimum: opt, changed: man !== opt, binding: g ? `${sn(g.ship_id)} lebih murah, gugur: ${g.reasons[0]}` : '' })
    }
    for (const [t, e] of Object.entries(r.plan.equipment_by_terminal)) {
      const tx = ex?.terminals.find((x) => x.terminal_id === t)
      out.push({ what: `alat ${t}`, manual: en(manual.equipment[t]), optimum: en(e), changed: manual.equipment[t] !== e, binding: tx?.neq_capped[0] ?? '' })
    }
    out.push({ what: 'mode perairan', manual: MODE_LABEL[manual.mode] ?? manual.mode, optimum: MODE_LABEL[r.plan.waterside_mode], changed: manual.mode !== r.plan.waterside_mode, binding: Object.entries(ex?.terminals[0]?.mode_limits ?? {}).map(([m, s]) => `${MODE_LABEL[m]}: ${s}`).join('; ') })
    return out
  }, [r, manual, ex, c])

  const delta = r?.npv != null && r.baseline_npv ? (r.npv / r.baseline_npv - 1) * 100 : undefined
  const fe = ex?.flows.find((x) => x.flow_id === flowSel) ?? ex?.flows[0]
  const tx = fe ? ex?.terminals.find((x) => x.terminal_id === fe.terminal_id) : undefined
  const badge = r ? <Badge kind="dihitung">dihitung · {r.method === 'milp' ? 'MILP HiGHS' : 'branch & bound'}</Badge> : <PH>{optim.status === 'running' ? 'menghitung…' : 'belum dijalankan'}</PH>

  return (
    <>
      <ScreenHeader step={10} kind="hasil" title="Optimasi" lead="Pilih yang dioptimasi dan batasannya, jalankan MILP, lalu bandingkan hasilnya dengan pilihan manual per flow." badge={badge} />

      <Split
        left={
          <div className="flex flex-col gap-5">
            <fieldset className="m-0 flex flex-col gap-2.5 border-0 p-0">
              <legend className="pb-2.5 text-xl">Objektif</legend>
              <label className="flex cursor-pointer items-center gap-2.5">
                <input type="radio" name="objektif" checked readOnly className="h-4 w-4 accent-hitam" />
                <span className="grow text-sm"><Tv v="obj.npv">Minimalkan NPV biaya total</Tv></span>
                <span className="text-[13px] text-abu">bawaan</span>
              </label>
              <label className="flex items-center gap-2.5 text-abu">
                <input type="radio" name="objektif" disabled className="h-4 w-4" />
                <span className="grow text-sm">Minimalkan unit cost</span>
                <span className="text-[13px]">metrik saja</span>
              </label>
              <Note>Demand per flow tidak bergantung keputusan, jadi min unit cost dengan biaya penuh = min NPV; Rp/t dan Rp/TEU tetap dilaporkan di layar 9 (SPEC §13 no. 2).</Note>
            </fieldset>
            <fieldset className="m-0 flex flex-col gap-2.5 border-0 p-0">
              <legend className="pb-2.5 text-xl">Yang dioptimasi</legend>
              {([['ship', 'Kapal per flow', 'dv.ship', 'y[f,k]'], ['equip', 'Alat per terminal', 'dv.equip', 'z[τ,e]'], ['water', 'Mode perairan', 'dv.waterside', 'w[m]'], ['phased', 'Kapal boleh berganti per fase', 'dv.ship_phase', 'x[f,p,k]']] as const).map(([id, label, v, sym]) => (
                <label key={id} className="flex cursor-pointer items-center gap-2.5">
                  <input type="checkbox" checked={vars[id]} onChange={() => setVars({ ...vars, [id]: !vars[id] })} className="h-4 w-4 accent-hitam" />
                  <span className="grow text-sm"><Tv v={v}>{label}</Tv></span>
                  <span className="font-mono text-[13px] text-abu">{sym}</span>
                </label>
              ))}
              {[['Kecepatan operasi', 'ditunda (dv.speed)'], ['Armada campuran', 'nanti']].map(([l, n]) => (
                <label key={l} className="flex items-center gap-2.5 text-abu">
                  <input type="checkbox" disabled className="h-4 w-4" />
                  <span className="grow text-sm">{l}</span>
                  <span className="text-[13px]">{n}</span>
                </label>
              ))}
              <Note>Yang tidak dicentang dipakai tetap dari pilihan manual (layar 6 dan 8). Kecepatan = Vs kapal.</Note>
            </fieldset>
          </div>
        }
        right={
          <div className="flex flex-col gap-5">
            <div className="flex flex-col gap-2.5">
              <h2 className="m-0 pb-0 text-xl font-normal">Batasan</h2>
              <span className="text-[13px] text-abu">Selalu aktif (bagian dari ruang keputusan)</span>
              <span className="text-sm"><Tv v="vessel.feasible">Draft, dermaga 0,85·LOA, LOA maks pelabuhan</Tv></span>
              <span className="text-sm"><Tv v="terminal.n_berth">BOR ≤ maks lewat jumlah tambatan</Tv></span>
              <span className="text-sm"><Tv v="waterside.depth_req">Kedalaman perlu = {c.kek_site.waterside.depth_rule === 'margin' ? `draft + ${num(c.kek_site.waterside.depth_margin_m, 1)} m` : `${num(c.kek_site.waterside.depth_factor_of_draft, 1)} × draft`} kapal penentu</Tv></span>
              <span className="pt-1 text-[13px] text-abu">Mode perairan yang boleh</span>
              {MODES.map((m) => (
                <span key={m} className="flex items-center gap-2.5">
                  <span className="grow text-sm">{MODE_LABEL[m]}</span>
                  <Toggle label={MODE_LABEL[m]} disabled={!vars.water} on={modes[m]} onClick={() => setModes({ ...modes, [m]: !modes[m] })} />
                </span>
              ))}
              <span className="pt-1 text-[13px] text-abu">Kunci kapal manual untuk flow</span>
              <span className="flex flex-wrap gap-x-3 gap-y-1">
                {c.flows.map((f) => (
                  <label key={f.id} className="flex cursor-pointer items-center gap-1.5 font-mono text-[13px]">
                    <input type="checkbox" disabled={!vars.ship} checked={!!locked[f.id]} onChange={() => setLocked({ ...locked, [f.id]: !locked[f.id] })} className="h-3.5 w-3.5 accent-hitam" />
                    {f.id}
                  </label>
                ))}
              </span>
              <Note>Jangkauan alat dan interval layanan ≤ lama konsumsi belum ada di engine.</Note>
            </div>
            <div className="flex flex-col gap-2 rounded-kontrol bg-permukaan p-4">
              <span className="flex"><span className="grow text-[13px] text-abu">Solver</span><span className="font-mono text-[13px]">HiGHS (MILP) · batas 60 s · gap 0,1 %</span></span>
              <span className="flex"><span className="grow text-[13px] text-abu"><Tv v="opt.candidate">Kandidat flow × kapal × alat</Tv></span><span className="font-mono text-[13px]">{ex ? num(ex.candidates.length) : '–'}</span></span>
              <span className="flex items-center"><span className="grow text-[13px] text-abu"><Tv v="opt.by_mode">Optimum tiap mode perairan</Tv> (+±7 s)</span><Toggle label="Optimum per mode" on={perMode} onClick={() => setPerMode(!perMode)} /></span>
              <Button variant="utama" onClick={run} disabled={optim.status === 'running' || (vars.water && !MODES.some((m) => modes[m]))}>{optim.status === 'running' ? 'Mengoptimasi…' : 'Jalankan optimasi'}</Button>
              {optim.status === 'running' && <Note>MILP, optimum per mode, dan penjelasan per flow dihitung (beberapa detik; K15 ±15 s).</Note>}
              {(optim.status === 'offline' || optim.status === 'error') && <span className="text-[13px] text-merah">{optim.status === 'offline' ? 'API tidak aktif.' : `Engine menolak: ${optim.error ?? ''}`}</span>}
              {r && (
                <span className="text-[13px]">
                  <span className={r.proven ? 'text-hitam' : 'text-merah'}>{statusText(r)}</span>
                  <span className="text-abu"> · {num(r.seconds, 1)} s (prakalkulasi {num(r.precalc_seconds, 2)} s{ex?.seconds ? `, penjelasan ${num(ex.seconds, 1)} s` : ''})</span>
                </span>
              )}
            </div>
          </div>
        }
      />

      <Section title="Konvergensi solver" aside={<span className="flex items-center gap-3"><span className="flex items-center gap-1.5 text-[13px] text-abu"><span className="inline-block h-0.5 w-4 bg-hitam" />solusi terbaik (incumbent)</span><span className="flex items-center gap-1.5 text-[13px] text-abu"><span className="inline-block h-0.5 w-4 bg-biru" />batas bawah (dual bound)</span>{r ? <Badge kind="dihitung">dihitung</Badge> : <PH />}</span>}>
        {points.length > 1 ? (
          <ConvergenceChart points={points} yUnit="NPV biaya total, Rp triliun" xUnit="waktu sejak mulai, detik" />
        ) : (
          <Note>{r ? 'Solver langsung menutup gap (tanpa titik antara) atau metode branch & bound dipilih.' : 'Jalankan optimasi untuk melihat incumbent dan batas bawah dari callback HiGHS.'}</Note>
        )}
        <Note>
          Bukti optimasi (<Tv v="opt.trace">jejak konvergensi</Tv>): HiGHS (branch-and-bound) merekam setiap solusi layak yang lebih baik (garis hitam, turun) dan batas bawah yang bisa dicapai (garis biru, naik). Saat keduanya bertemu, gap tertutup dan solusi terbukti optimal, bukan sekadar
          "tidak membaik lagi" seperti iterasi Evolver. Waktu termasuk prakalkulasi dan pembangunan model.
        </Note>
      </Section>

      {r && r.by_mode.length > 0 && (
        <Section title="Optimum per mode perairan" aside={<Badge kind="dihitung">dihitung</Badge>}>
          <Table
            rowKey={(m) => m.mode}
            rows={r.by_mode}
            selected={(m) => m.mode === r.plan?.waterside_mode}
            columns={[
              { key: 'm', head: 'Mode', width: 170, render: (m) => MODE_LABEL[m.mode] },
              { key: 'n', head: 'NPV optimum', width: 150, mono: true, render: (m) => <Tv v="opt.by_mode" ctx={{ terminal: m.mode }}>{T(m.npv)}</Tv> },
              { key: 'd', head: 'Δ vs optimum', width: 130, mono: true, render: (m) => (m.npv != null && r.npv != null ? M(m.npv - r.npv) : 'tidak layak') },
              { key: 's', head: 'Status', render: (m) => <span className="text-[13px] text-abu">{m.status}</span> },
            ]}
          />
        </Section>
      )}

      <Section
        title="Hasil optimasi vs pilihan manual"
        aside={
          r ? (
            <span className="flex items-center gap-2">
              <span className="text-[13px] text-abu">NPV manual <Tv v="obj.npv">{T(r.baseline_npv)}</Tv> → optimum <Tv v="opt.milp">{T(r.npv)}</Tv></span>
              {delta !== undefined && <Badge kind={delta <= 0 ? 'baik' : 'buruk'}>{`${delta > 0 ? '+' : '−'}${num(Math.abs(delta), 2)} %`}</Badge>}
            </span>
          ) : <PH />
        }
      >
        {r ? (
          <>
            <Table
              rowKey={(x) => x.what}
              rows={rows}
              muted={(x) => !x.changed}
              columns={[
                { key: 'w', head: 'Keputusan', width: 120, mono: true, render: (x) => <span className="text-[13px]">{x.what}</span> },
                { key: 'm', head: 'Manual', width: 190, render: (x) => x.manual },
                { key: 'o', head: 'Optimum', width: 220, render: (x) => <Tv v={x.what.startsWith('alat') ? 'dv.equip' : x.what === 'mode perairan' ? 'dv.waterside' : 'dv.ship'} ctx={{ flow: x.what }}>{x.optimum}</Tv> },
                { key: 'd', head: '', width: 80, render: (x) => (x.changed ? <Badge kind="aktif">berubah</Badge> : <span className="font-mono text-[13px] text-abu">tetap</span>) },
                { key: 'b', head: <Tv v="opt.active_constraints">Batasan aktif</Tv>, render: (x) => <span className="text-[13px] text-abu">{x.binding}</span> },
              ]}
            />
            <span className="flex items-center gap-2">
              <Button variant="utama" onClick={applySolution} disabled={optim.applied}>{optim.applied ? 'Solusi dipakai' : 'Pakai solusi'}</Button>
              {optim.previous && <Button variant="garis" onClick={restoreManual}>Kembalikan manual</Button>}
              {optim.applied && <Button variant="tipis" onClick={() => setScreen(9)}>Lihat layar 9 →</Button>}
              <Note>Pakai solusi menulis kapal, kapal per fase, alat dan mode ke rencana aktif (plans[0]); layar 6–9 terhitung ulang. NPV evaluasi ulang calculate(): <Tv v="obj.npv">{T(r.npv_calculate)}</Tv>.</Note>
            </span>
            {r.notes.length > 0 && <Note>Catatan: {r.notes.join(' · ')}</Note>}
          </>
        ) : (
          <Note>Belum ada hasil. Pembanding = pilihan manual saat optimasi dijalankan (kapal layar 6, alat & mode layar 8).</Note>
        )}
      </Section>

      <Section title="Penjelasan per flow" aside={ex?.flows.length ? <Badge kind="dihitung">dihitung · optimasi ulang terkunci</Badge> : <PH />}>
        {fe ? (
          <>
            <Tabs mono items={ex!.flows.map((x) => ({ id: x.flow_id, label: x.flow_id }))} value={fe.flow_id} onChange={setFlowSel} />
            <div className="flex w-full flex-col border-y border-garis md:flex-row">
              {fe.alternatives.map((a, i) => (
                <div key={a.rank} className={`flex grow basis-0 flex-col gap-1.5 py-4 ${i === 0 ? 'pr-4' : 'border-l border-garis px-4'}`} style={i === 0 ? { boxShadow: 'inset 0 3px 0 var(--color-biru)' } : undefined}>
                  <span className="text-[13px] text-abu">{a.rank === 1 ? 'Terpilih' : `Alternatif ${a.rank}`}</span>
                  <span className="text-base font-medium">{[...new Set(a.ships)].map(shipName).join(' → ')}</span>
                  <span className="font-mono text-[13px] text-abu"><Tv v="opt.explain" ctx={{ flow: fe.flow_id }}>{a.rank === 1 ? `PV pelayaran ${rp(fe.pv_ship)}` : `NPV ${M(a.delta)}`}</Tv></span>
                  {a.rank > 1 && <span className="text-[13px] text-abu">{a.reason.split(': ').slice(1).join(': ')}</span>}
                  {Object.keys(a.adjusted).length > 0 && <span className="text-[13px] text-abu">menyesuaikan: {Object.entries(a.adjusted).map(([g, s]) => `${g} → ${s.map(shipName).join('/')}`).join(', ')}</span>}
                </div>
              ))}
            </div>
            <Note>Alternatif = optimasi ulang dengan kapal peringkat sebelumnya dilarang untuk flow ini; alat dan mode solusi tetap, flow lain di terminal yang sama boleh menyesuaikan. Δ NPV dihitung penuh (= calculate).</Note>
            {fe.cheaper_infeasible.length > 0 && (
              <div className="flex flex-col gap-1">
                <span className="text-[13px] font-medium text-abu"><Tv v="opt.active_constraints" ctx={{ flow: fe.flow_id }}>Lebih murah pelayarannya, tetapi gugur</Tv></span>
                {fe.cheaper_infeasible.map((g) => (
                  <span key={g.ship_id} className="text-[13px]"><span className="font-medium">{shipName(g.ship_id)}</span> <span className="font-mono text-abu">PV pelayaran {rp(g.pv_ship)}</span> · <span className="text-merah">{g.reasons.join('; ')}</span></span>
                ))}
              </div>
            )}
            {tx && (
              <div className="flex max-w-[640px] flex-col">
                <DefRow label={`Kapal penentu ${tx.terminal_id}`} justify>{shipName(tx.governing_ship ?? undefined)} · T {num(tx.draft, 2)} m</DefRow>
                <DefRow label="Kedalaman desain" justify><Tv v="opt.depth_level" ctx={{ terminal: tx.terminal_id }}>{`${num(tx.depth, 2)} m · level ${tx.level} dari ${tx.n_levels}`}</Tv></DefRow>
                <DefRow label="BOR puncak" justify><Tv v="terminal.bor" ctx={{ terminal: tx.terminal_id, year: tx.bor_year }}>{`${num(tx.bor_peak * 100, 1)} % (th ${tx.bor_year}) · maks ${num(tx.bor_limit * 100, 0)} %${tx.bor_near_limit ? ' · mendekati batas' : ''}`}</Tv></DefRow>
                <DefRow label="Tambatan akhir horizon" justify><span className="font-mono">{num(tx.n_berth)}</span></DefRow>
                <DefRow label="Alat per tambatan" justify>{tx.neq_capped.length ? tx.neq_capped.join('; ') : 'tidak terpotong batas'}</DefRow>
                <DefRow label="Batas mode perairan" justify last>{Object.keys(tx.mode_limits).length ? Object.entries(tx.mode_limits).map(([m, s]) => `${MODE_LABEL[m]}: ${s}`).join('; ') : 'semua mode layak di semua level'}</DefRow>
              </div>
            )}
          </>
        ) : (
          <Note>Tiga kandidat terbaik per flow dan batasan aktif muncul setelah optimasi dijalankan.</Note>
        )}
      </Section>
    </>
  )
}
