import { useState, type ReactNode } from 'react'
import type { Case } from '../api/case'
import { C, ColumnStack } from '../charts/charts'
import { Tv } from '../components/trace'
import { Badge, DefRow, EditNum, KpiStrip, Legend, Note, PH, ScreenHeader, Section, Slider, Split, Table, Tabs } from '../components/ui'
import { TOTAL, buildYears, rp, scalar, series, sum, useCalc, withAgg, withInvest } from '../lib/engine'
import { num } from '../lib/format'
import { useField } from '../lib/useField'
import { INVEST_ITEMS, INVEST_SCHEDULE, KPI_SUMMARY, SHIPPING_BY_YEAR } from '../mock/placeholders'
import { usePlanner } from '../store'

type Cat = 'infrastruktur' | 'alat' | 'penyimpanan'
const CATS: Cat[] = ['infrastruktur', 'alat', 'penyimpanan']
const CAT_COLOR: Record<Cat, string> = { infrastruktur: C.hitam, alat: C.biru, penyimpanan: C.hijau }
/** variabel investasi → kategori tumpukan grafik */
const CAT_OF: Record<string, Cat> = {
  'invest.berth': 'infrastruktur', 'invest.waterside': 'infrastruktur', 'invest.handling': 'alat', 'invest.yard_equipment': 'alat',
  'invest.storage': 'penyimpanan', 'invest.pipeline': 'penyimpanan',
}
const FACILITY: Record<string, string> = { cy: 'Lapangan petikemas (CY)', gc: 'Lapangan / gudang GC', bulk: 'Silo curah kering', liquid: 'Tangki timbun' }
type LifeKey = keyof Omit<NonNullable<Case['params']['economic_life']>, 'refs' | 'note'>
/** umur ekonomis per kategori aset (params.economic_life), urutan tampil */
const LIFE: { key: LifeKey; label: string }[] = [
  { key: 'berth', label: 'Dermaga MP & jetty' }, { key: 'waterside', label: 'Trestle & keruk kolam' },
  { key: 'storage', label: 'Penyimpanan' }, { key: 'pipeline', label: 'Pipa curah cair' },
  { key: 'handling', label: 'Alat B/M dermaga' }, { key: 'yard_equipment', label: 'Alat lapangan' }, { key: 'trucks', label: 'Truk dermaga–lapangan' },
]
const UNIT_KEYS = ['ton', 'TEU'] as const
const unitLabel = (u: string) => (u === 'TEU' ? 'Rp/TEU' : 'Rp/t')
const per = (u: string) => (u === 'TEU' ? 'TEU' : 't')
/** Rp per satuan ringkas: ribu (rb) atau juta (jt). */
const rpu = (x: number | undefined) => (x === undefined ? '–' : Math.abs(x) >= 1e6 ? `${num(x / 1e6, 2)} jt` : `${num(x / 1e3, 0)} rb`)

function LifeRow({ k, label, last }: { k: LifeKey; label: string; last?: boolean }) {
  const f = useField(['params', 'economic_life', k], `Umur ekonomis ${label}`)
  return <DefRow label={label} justify last={last}><EditNum {...f} unit="th" digits={0} /></DefRow>
}

export default function S09Investasi() {
  const { caseData: c, setInput } = usePlanner()
  const calc = useCalc()
  const ires = withInvest(calc.ok ? calc.result : undefined)
  const ares = withAgg(calc.ok ? calc.result : undefined)
  const shipRes = calc.ok && calc.result?.modules.includes('shipcost') ? calc.result : undefined
  const plan = c.plans?.[0]
  const nYears = c.horizon.years ?? 20
  const y0 = ires?.invest_start_year ?? 1 - c.horizon.construction_lead_years
  const years = Array.from({ length: nYears + 1 - y0 }, (_, i) => i + y0)
  const opYears = Array.from({ length: nYears }, (_, i) => i + 1)
  const [ucYear, setUcYear] = useState(1)
  const disc = useField(['params', 'discount_rate'], 'Discount rate')
  const lead = useField(['horizon', 'construction_lead_years'], 'Masa konstruksi')
  const lookB = useField(['horizon', 'berth_lookahead_years'], 'Lookahead tambatan')
  const lookS = useField(['horizon', 'storage_lookahead_years'], 'Lookahead penyimpanan')
  const omInfra = useField(['params', 'om_rate_infra'], 'O&M infrastruktur')
  const omEq = useField(['params', 'om_rate_equipment'], 'O&M alat')
  const staging = plan?.staging ?? 'phase'
  const esc = c.params.apply_escalation ?? false

  // baris item investasi dari engine (variabel × kunci)
  const termName = (id: string) => c.kek_site.terminals.find((t) => t.id === id)?.name ?? id
  const eqName = (id: string) => c.storage.yard_equipment?.find((e) => e.id === id)?.name.replace(/ \(.*\)$/, '') ?? id
  const label = (vid: string, key: string) => {
    switch (vid) {
      case 'invest.berth': return `${termName(key)} · tambatan`
      case 'invest.handling': return `Alat B/M ${key}`
      case 'invest.waterside': return `Trestle & keruk ${key}`
      case 'invest.storage': return FACILITY[key] ?? key
      case 'invest.pipeline': return `Pipa ${key}`
      default: return eqName(key)
    }
  }
  const items = ires
    ? Object.keys(CAT_OF).flatMap((vid) => Object.entries(ires.values[vid] ?? {}).flatMap(([key, s]) => {
        const arr = Array.isArray(s) ? s : []
        return sum(arr) ? [{ vid, key, label: label(vid, key), cat: CAT_OF[vid], arr, years: buildYears(ires, arr), total: sum(arr) ?? 0 }] : []
      }))
    : []
  const totalSeries = series(ires, 'invest.total', TOTAL)
  const grand = sum(totalSeries)
  const shipping = (y: number) => (shipRes ? c.flows.reduce((a, f) => a + (series(shipRes, 'shipcost.total', f.id)?.[y - 1] ?? 0), 0) : 0)
  const columns = ires
    ? years.map((y) => [shipping(y) / 1e9, ...CATS.map((cat) => items.filter((it) => it.cat === cat).reduce((a, it) => a + (it.arr[y - y0] ?? 0), 0) / 1e9)])
    : INVEST_SCHEDULE.map((col, y) => [SHIPPING_BY_YEAR[y], ...col])
  const xLabels = ires ? [years[0], 5, 10, 15, nYears].map((y) => `th ${y}`) : ['th 1', 'th 5', 'th 10', 'th 15', 'th 20']

  // agregasi (§5.9)
  const tc = series(ares, 'agg.tc', TOTAL)
  const capital = series(ares, 'agg.capital', TOTAL)
  const om = series(ares, 'agg.om', TOTAL)
  const idle = series(ares, 'agg.idle', TOTAL)
  const npv = scalar(ares, 'obj.npv', TOTAL)
  const ann = (k: string) => scalar(ares, 'agg.annuity', k)
  const lcu = (k: string) => scalar(ares, 'agg.lcu', k)
  const kpis = ares
    ? [
        { label: `Total biaya th 1–${nYears} (nominal)`, value: rp(sum(tc)), v: 'agg.tc', ctx: { flow: TOTAL, year: 1 } },
        ...UNIT_KEYS.filter((u) => ann(u) !== undefined).map((u) => ({
          label: `Anuitas unit cost · ${unitLabel(u)}`, value: rpu(ann(u)), v: 'agg.annuity', ctx: { flow: u },
          delta: <Tv v="agg.lcu" ctx={{ flow: u }} className="text-[13px] text-abu">levelized {rpu(lcu(u))}</Tv>,
        })),
        { label: 'NPV biaya total · objektif', value: rp(npv), v: 'obj.npv', ctx: { flow: TOTAL }, final: true,
          delta: Object.keys(calc.result?.incomplete ?? {}).length ? <Badge kind="gugur">belum lengkap · tanpa {Object.keys(calc.result?.incomplete ?? {}).join(', ')}</Badge> : undefined },
      ]
    : KPI_SUMMARY
  const tcColumns = ares ? opYears.map((y) => [shipping(y) / 1e9, (capital?.[y - 1] ?? 0) / 1e9, (om?.[y - 1] ?? 0) / 1e9]) : []

  // tabel per tahun: TC, komponen, menganggur, UC & PV UC per kelompok satuan
  const yearRows: { v: string; key: string; label: ReactNode; arr: number[]; scale: number; digits: number; strong?: boolean }[] = ares
    ? [
        { v: 'agg.tc', key: TOTAL, label: 'TC', arr: tc ?? [], scale: 1e9, digits: 0, strong: true },
        { v: 'shipcost.total', key: '', label: 'Pelayaran', arr: opYears.map(shipping), scale: 1e9, digits: 0 },
        { v: 'agg.capital', key: TOTAL, label: 'Beban modal', arr: capital ?? [], scale: 1e9, digits: 0 },
        { v: 'agg.om', key: TOTAL, label: 'O&M', arr: om ?? [], scale: 1e9, digits: 0 },
        { v: 'agg.idle', key: TOTAL, label: 'Menganggur', arr: idle ?? [], scale: 1e9, digits: 0 },
        ...UNIT_KEYS.flatMap((u) => series(ares, 'agg.uc', u)
          ? [
              { v: 'agg.uc', key: u, label: `UC ${unitLabel(u)}`, arr: series(ares, 'agg.uc', u) ?? [], scale: 1e3, digits: 0, strong: true },
              { v: 'agg.pv_uc', key: u, label: `PV UC ${unitLabel(u)}`, arr: series(ares, 'agg.pv_uc', u) ?? [], scale: 1e3, digits: 0 },
            ]
          : []),
      ]
    : []

  // alokasi per flow
  const flowRows = ares
    ? [
        ...c.flows.filter((f) => ares.values['agg.flow_cost']?.[f.id] !== undefined).map((f) => {
          const unit = ares.units[f.id] ?? (f.unit === 'TEU' ? 'TEU' : 'ton')
          return {
            key: f.id, group: false, label: f.id, unit,
            ship: sum(series(ares, 'shipcost.total', f.id)), shared: sum(series(ares, 'agg.shared', f.id)) ?? 0,
            cost: sum(series(ares, 'agg.flow_cost', f.id)), uc: series(ares, 'agg.uc', f.id)?.[ucYear - 1], ann: ann(f.id), lcu: lcu(f.id),
          }
        }),
        ...UNIT_KEYS.filter((u) => ann(u) !== undefined).map((u) => {
          const fids = c.flows.filter((f) => ares.units[f.id] === u).map((f) => f.id)
          const tot = (vid: string) => fids.reduce((a, f) => a + (sum(series(ares, vid, f)) ?? 0), 0)
          return {
            key: u, group: true, label: `Σ flow ${u}`, unit: u, ship: tot('shipcost.total'), shared: tot('agg.shared'), cost: tot('agg.flow_cost'),
            uc: series(ares, 'agg.uc', u)?.[ucYear - 1], ann: ann(u), lcu: lcu(u),
          }
        }),
      ]
    : []
  type FlowRow = (typeof flowRows)[number]
  const groupName = (k: string) =>
    c.kek_site.terminals.some((t) => t.id === k) ? `terminal ${k}` : FACILITY[k] ?? (c.flows.some((f) => f.id === k) ? `pipa ${k}` : eqName(k))
  const idleGroups = ares ? Object.entries(ares.values['agg.idle'] ?? {}).filter(([k, s]) => k !== TOTAL && Array.isArray(s) && (sum(s) ?? 0) > 1e6) : []

  return (
    <>
      <ScreenHeader step={9} kind="hasil" title="Investasi & ringkasan biaya" lead="Jadwal investasi terminal dan perairan, digabung dengan biaya pelayaran menjadi total cost, unit cost per satuan, anuitas, dan NPV."
        badge={ares ? <Badge kind="dihitung">investasi, total cost, unit cost & NPV dihitung engine</Badge> : <PH>placeholder · API tidak aktif</PH>} />

      <KpiStrip items={kpis} ctx={{ flow: TOTAL, year: 1 }} />
      <Note>
        {ares
          ? <>TC = biaya pelayaran + <Tv v="agg.capital" ctx={{ flow: TOTAL, year: 1 }}>beban modal</Tv> investasi (dicicil selama umur ekonomis sejak tahun pakai) + O&M; NPV didiskon ke th 0. Excel K15 membagi investasi awal 20 th tanpa bunga dan tidak punya NPV (A31), K384 tangki tidak ikut dijumlahkan (A32). Investasi Σ nominal {rp(grand)}.</>
          : <>Semua angka placeholder sampai API aktif.</>}
      </Note>

      <div className="flex w-full flex-col gap-4 md:flex-row md:items-center md:gap-8">
        <div className="w-full shrink-0 md:w-[392px]">
          <Slider label={`Discount rate (I9)${disc.changed ? ' · diubah' : ''}`} value={disc.value * 100} min={4} max={16} step={0.5} display={`${num(disc.value * 100, 1)} %`} onChange={(v) => disc.onChange(v / 100)} />
        </div>
        <Note><Tv v="in.param.discount_rate">Discount rate</Tv> mengubah <Tv v="obj.npv" ctx={{ flow: TOTAL }}>NPV biaya total</Tv>, beban modal (CRF), PV unit cost & anuitas, dan PV opsi perairan di layar 8; engine menghitung ulang langsung.</Note>
      </div>

      <Section title="Total cost per tahun" aside={<span className="flex items-center gap-3"><Legend items={[{ color: C.abu, label: 'pelayaran' }, { color: C.hitam, label: 'beban modal' }, { color: C.biru, label: 'O&M' }]} />{ares ? <Badge kind="dihitung">dihitung</Badge> : <PH />}</span>}>
        {ares
          ? <ColumnStack columns={tcColumns} colors={[C.abu, C.hitam, C.biru]} height={200} labels={[1, 5, 10, 15, nYears].map((y) => `th ${y}`)} yUnit="Rp miliar" xUnit="tahun operasi" />
          : <PH>placeholder · API tidak aktif</PH>}
        {ares && (
          <div className="w-full overflow-x-auto">
            <table className="w-full border-collapse font-mono text-[13px]">
              <thead>
                <tr className="border-b border-hitam text-abu">
                  <th className="py-2 pr-2 text-left font-sans font-medium">Tahun</th>
                  {yearRows.map((r) => <th key={`${r.v}:${r.key}`} className="py-2 pl-2 text-right font-sans font-medium">{r.label}</th>)}
                </tr>
                <tr className="border-b border-garis text-abu">
                  <th />
                  {yearRows.map((r) => <th key={`${r.v}:${r.key}`} className="pb-1 pl-2 text-right font-normal">{r.scale === 1e9 ? 'Rp M' : 'rb'}</th>)}
                </tr>
              </thead>
              <tbody>
                {opYears.map((y) => (
                  <tr key={y} className="border-b border-garis">
                    <td className="py-1.5 pr-2 text-left">{y}</td>
                    {yearRows.map((r) => {
                      const v = r.arr[y - 1] ?? 0
                      return (
                        <td key={`${r.v}:${r.key}`} className={`pl-2 text-right ${r.strong ? 'font-medium' : ''}`}>
                          {Math.abs(v) > 1e-6
                            ? <Tv v={r.v} ctx={{ flow: r.key || undefined, year: y }} value={num(v / r.scale, r.digits)} className="no-underline">{num(v / r.scale, r.digits)}</Tv>
                            : <span className="text-garis">·</span>}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Note>
          <Tv v="agg.uc" ctx={{ flow: 'ton', year: 1 }}>Unit cost</Tv> dipisah per satuan (A7): Σ biaya flow ton / Σ ton dan Σ biaya flow petikemas / Σ TEU; Excel membagi semua biaya dengan muatan setara ton (TEU × ton/TEU). <Tv v="agg.pv_uc" ctx={{ flow: 'ton', year: 1 }}>PV UC</Tv> = UC / (1 + r)^t; <Tv v="agg.annuity" ctx={{ flow: 'ton' }}>anuitas</Tv> = PMT(r, {nYears}, Σ PV UC) seperti K15, <Tv v="agg.lcu" ctx={{ flow: 'ton' }}>levelized</Tv> = Σ PV biaya / Σ PV muatan (A33). Kapasitas menganggur termasuk di TC tetapi tidak di UC.
        </Note>
      </Section>

      <Section title="Alokasi per flow" aside={ares ? <Badge kind="dihitung">dihitung · Σ {nYears} th, Rp miliar</Badge> : <PH />}>
        {ares ? (
          <>
            <div className="w-full max-w-[392px]">
              <Slider label="Tahun unit cost" value={ucYear} min={1} max={nYears} step={1} display={`th ${ucYear}`} onChange={setUcYear} input={false} />
            </div>
            <Table<FlowRow>
              rowKey={(r) => r.key}
              rows={flowRows}
              groupStart={(r, i) => !(r.group && i > 0 && flowRows[i - 1].group)}
              columns={[
                { key: 'f', head: 'Flow', width: 120, render: (r) => <span className={r.group ? 'font-medium' : 'font-mono'}>{r.label}</span> },
                { key: 's', head: 'Pelayaran langsung Σ', mono: true, render: (r) => r.group ? num((r.ship ?? 0) / 1e9, 1) : <Tv v="shipcost.total" ctx={{ flow: r.key, year: ucYear }}>{num((r.ship ?? 0) / 1e9, 1)}</Tv> },
                { key: 'b', head: 'Bagian biaya bersama Σ', mono: true, render: (r) => r.group ? num(r.shared / 1e9, 1) : <Tv v="agg.shared" ctx={{ flow: r.key, year: ucYear }}>{num(r.shared / 1e9, 1)}</Tv> },
                { key: 'c', head: 'Biaya flow Σ', mono: true, render: (r) => r.group ? num((r.cost ?? 0) / 1e9, 1) : <Tv v="agg.flow_cost" ctx={{ flow: r.key, year: ucYear }}>{num((r.cost ?? 0) / 1e9, 1)}</Tv> },
                { key: 'u', head: `UC th ${ucYear}`, mono: true, render: (r) => r.uc ? <Tv v="agg.uc" ctx={{ flow: r.key, year: ucYear }}>{`${rpu(r.uc)}/${per(r.unit)}`}</Tv> : <span className="text-garis">·</span> },
                { key: 'a', head: 'Anuitas (K15)', mono: true, render: (r) => <Tv v="agg.annuity" ctx={{ flow: r.key }}>{`${rpu(r.ann)}/${per(r.unit)}`}</Tv> },
                { key: 'l', head: 'Levelized', mono: true, render: (r) => <Tv v="agg.lcu" ctx={{ flow: r.key }}>{`${rpu(r.lcu)}/${per(r.unit)}`}</Tv> },
              ]}
            />
          </>
        ) : <PH>placeholder · API tidak aktif</PH>}
        <Note>
          Biaya bersama dibagi menurut pemakaian (SPEC §13 no. 9): tambatan, alat B/M & trestle/keruk per terminal menurut <Tv v="terminal.berth_days">berth-days</Tv> terhadap kapasitas tambatan terpasang × hari kerja × BOR maks; penyimpanan, alat lapangan & truk menurut <Tv v="storage.throughput">arus Q</Tv> terhadap kapasitas terpasang; pipa langsung ke flow-nya.
          {ares && idleGroups.length > 0 && <> Kapasitas menganggur Σ {rp(sum(idle))}: {idleGroups.map(([k, s]) => `${groupName(k)} ${rp(sum(s as number[]))}`).join(', ')}.</>}
        </Note>
      </Section>

      <Section title="Pola bangun & harga">
        <Split
          left={
            <>
              <DefRow label={<Tv v="dv.staging">Pola bangun</Tv>} justify>
                <span className="w-[260px]"><Tabs items={[{ id: 'phase', label: 'Per tahap' }, { id: 'incremental', label: 'Saat dibutuhkan' }]} value={staging} onChange={(v) => setInput(['plans', 0, 'staging'], v, 'Pola bangun investasi')} /></span>
              </DefRow>
              <DefRow label={<Tv v="in.horizon.lead">Masa konstruksi</Tv>} justify><EditNum {...lead} unit="th" digits={0} /></DefRow>
              <DefRow label={<Tv v="in.horizon.berth_lookahead">Lookahead tambatan, alat B/M, perairan</Tv>} justify><EditNum {...lookB} unit="th" digits={0} /></DefRow>
              <DefRow label={<Tv v="in.horizon.storage_lookahead">Lookahead penyimpanan, alat lapangan, truk, pipa</Tv>} justify last><EditNum {...lookS} unit="th" digits={0} /></DefRow>
            </>
          }
          right={
            <>
              <DefRow label={<Tv v="in.param.apply_escalation">Eskalasi harga</Tv>} justify>
                <span className="w-[200px]"><Tabs items={[{ id: 'off', label: 'Mati' }, { id: 'on', label: 'Hidup' }]} value={esc ? 'on' : 'off'} onChange={(v) => setInput(['params', 'apply_escalation'], v === 'on', 'Terapkan eskalasi')} /></span>
              </DefRow>
              <DefRow label={<Tv v="in.param.escalation_infra">Eskalasi infrastruktur</Tv>} justify><span className="font-mono">{num(c.params.escalation_infra * 100, 1)} %/th</span></DefRow>
              <DefRow label={<Tv v="in.param.escalation_equipment">Eskalasi alat</Tv>} justify><span className="font-mono">{num(c.params.escalation_equipment * 100, 1)} %/th</span></DefRow>
              <DefRow label={<Tv v="in.price.berth">Harga satuan</Tv>} justify last><span className="text-[13px] text-abu">{`${c.unit_prices.length} item · tahun ${c.unit_prices[0]?.year ?? '–'}`}</span></DefRow>
            </>
          }
        />
        <Note>
          {staging === 'incremental'
            ? <>Saat dibutuhkan: bila kebutuhan tahun t melampaui kapasitas terpasang, dibangun di tahun t − masa konstruksi untuk kebutuhan terbesar N tahun ke depan (lookahead).</>
            : <>Per tahap: tiap <Tv v="in.horizon.phases">tahap</Tv> ({c.horizon.phases.map((p) => `${p.name} ${p.start_year}–${p.end_year}`).join(', ')}) dibangun di awal tahap − masa konstruksi untuk kebutuhan terbesar tahap itu; lookahead tidak dipakai.</>}
          {' '}Eskalasi {esc ? 'hidup' : 'mati'}: harga di tahun bangun t = harga dasar × (1 + e)^t, th 0 = tahun harga satuan; Excel K15 tidak menerapkannya (A27) dan menaruh dermaga & trestle di th −1 walau masa konstruksi 1 th (A26).
        </Note>
      </Section>

      <Section title="Beban modal & O&M">
        <Split
          left={<>{LIFE.map((l, i) => <LifeRow key={l.key} k={l.key} label={l.label} last={i === LIFE.length - 1} />)}</>}
          right={
            <>
              <DefRow label={<Tv v="in.param.om_rate_infra">O&M infrastruktur</Tv>} justify><EditNum {...omInfra} unit="%/th" digits={1} scale={100} /></DefRow>
              <DefRow label={<Tv v="in.param.om_rate_equipment">O&M alat</Tv>} justify last><EditNum {...omEq} unit="%/th" digits={1} scale={100} /></DefRow>
            </>
          }
        />
        <Note>
          <Tv v="in.param.economic_life">Umur ekonomis</Tv>: investasi I di tahun bangun b menjadi <Tv v="agg.capital" ctx={{ flow: TOTAL, year: 1 }}>beban modal</Tv> I · (1 + r)^(L − 1) · CRF(r, umur) per tahun sejak tahun pakai b + L sampai th {nYears} (L = masa konstruksi; aset yang habis umur dianggap diganti). Bagian setelah horizon tidak dihitung = nilai sisa. <Tv v="agg.om" ctx={{ flow: TOTAL, year: 1 }}>O&M</Tv> = persen investasi terpasang per tahun; K15 0 % seperti Excel.
        </Note>
      </Section>

      <Section title="Arus kas: investasi + pelayaran" aside={<span className="flex items-center gap-3"><Tv v="invest.total" ctx={{ flow: TOTAL, year: y0 }} className="font-mono text-[13px]">ƒx investasi/th</Tv><Legend items={[{ color: C.abu, label: 'biaya pelayaran' }, ...CATS.map((cat) => ({ color: CAT_COLOR[cat], label: cat }))]} /></span>}>
        <ColumnStack columns={columns} colors={[C.abu, ...CATS.map((cat) => CAT_COLOR[cat])]} height={200} labels={xLabels} yUnit="Rp miliar" xUnit="tahun (bangun / operasi)" />
        <Note>
          <Tv v="shipcost.total">Biaya pelayaran</Tv> (semua flow, layar 7) ditumpuk dengan <Tv v="invest.total">investasi</Tv> nominal di tahun bangunnya{ires ? '' : ' (placeholder)'}; th {y0} = investasi awal sebelum operasi. Total cost di atas memakai beban modal, bukan arus kas ini.
        </Note>
      </Section>

      <Section title="Jadwal investasi" aside={ires ? <Badge kind="dihitung">dihitung · Rp miliar per tahun bangun</Badge> : <PH />}>
        {ires ? (
          <div className="w-full overflow-x-auto">
            <table className="w-full table-fixed border-collapse font-mono text-sm">
              <thead>
                <tr className="border-b border-hitam text-[13px] text-abu">
                  <th className="w-[200px] py-2 text-left font-sans font-medium">Item</th>
                  {years.map((y) => <th key={y} className="text-right font-normal">{y}</th>)}
                </tr>
              </thead>
              <tbody>
                {[...items, { vid: 'invest.total', key: TOTAL, label: 'Total', arr: totalSeries ?? [] }].map((it) => (
                  <tr key={`${it.vid}:${it.key}`} className={`border-b ${it.vid === 'invest.total' ? 'border-hitam font-medium' : 'border-garis'}`}>
                    <td className="py-2 font-sans">{it.label}</td>
                    {it.arr.map((v, i) => (
                      <td key={i} className="text-right">
                        {Math.abs(v) > 1e-6
                          ? <Tv v={it.vid} ctx={{ flow: it.key, terminal: it.key, year: i + y0 }} value={num(v / 1e9, 1)} className="no-underline">{num(v / 1e9, 1)}</Tv>
                          : <span className="text-garis">·</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <PH>placeholder · API tidak aktif</PH>}
        <Note>
          Tambatan & <Tv v="invest.handling">alat B/M</Tv> mengikuti <Tv v="terminal.n_berth">kebutuhan tambatan</Tv>; <Tv v="invest.waterside">trestle</Tv> dibangun penuh bersama tambatan pertama tiap terminal, keruk kolam tambat per tambatan yang ditambahkan.
          <Tv v="invest.storage"> Penyimpanan</Tv> dari kapasitas terpasang (Excel memakai baris penambahan untuk GC, A28), <Tv v="invest.yard_equipment">alat lapangan & truk</Tv> (truk tidak diinvestasikan Excel, A25), <Tv v="invest.pipeline">pipa CC</Tv> dengan trestle desain (A30).
        </Note>
      </Section>

      <Section title="Item investasi">
        <Table
          rowKey={(r) => `${r.v}:${r.item}`}
          rows={ires ? items.map((it) => ({ v: it.vid, key: it.key, item: it.label, cat: it.cat, years: it.years.join(', '), value: rp(it.total), y: it.years[0] ?? y0 })) : INVEST_ITEMS.map((r) => ({ ...r, key: '', y: 0 }))}
          columns={[
            { key: 'i', head: 'Item', width: 260, render: (r) => r.item },
            { key: 'c', head: 'Kategori', width: 140, render: (r) => <span className="text-[13px] text-abu">{r.cat}</span> },
            { key: 'y', head: 'Tahun bangun', width: 150, mono: true, render: (r) => <Tv v="dv.staging">{r.years}</Tv> },
            { key: 'v', head: 'Nilai Σ nominal', mono: true, render: (r) => <Tv v={r.v} ctx={{ flow: r.key, terminal: r.key, year: r.y }} className={ires ? '' : 'text-abu'}>{r.value}</Tv> },
          ]}
        />
        <Note>
          <Tv v="in.price.berth">{`Harga satuan dari ${c.unit_prices.length} item sheet Investasi (${c.unit_prices[0]?.year})`}</Tv>; kunci harga per terminal dan <Tv v="in.storage.price_keys">per fasilitas penyimpanan</Tv> bisa diganti di kasus (mis. silo memakai harga tangki seperti Excel, atau harga silo spesifikasi Fasilitas Daratan).
          {ires ? ` Σ semua item ${rp(grand)}.` : ' Semua nilai placeholder.'}
        </Note>
      </Section>
    </>
  )
}
