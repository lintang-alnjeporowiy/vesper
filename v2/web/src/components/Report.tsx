// Rangkuman per fase (layar 11) dan tampilan cetak/PDF (Tahap 11). Angka dari /report (engine).
import { Fragment } from 'react'
import type { Kpi, Summary, SumBlock, SumRow } from '../api/case'
import { TornadoSigned } from '../charts/charts'
import { num } from '../lib/format'
import { fmtCell, rowCtx, unitLabel, valueLabel } from '../lib/report'
import { Tv } from './trace'

const MODE_LABEL: Record<string, string> = { trestle: 'trestle penuh', mixed: 'trestle + keruk', dredge: 'keruk penuh' }
const T = (v: number | null | undefined) => (v == null ? '–' : `Rp ${num(v / 1e12, 3)} T`)
const M = (v: number | null | undefined) => (v == null ? '–' : Math.abs(v) >= 1e12 ? `Rp ${num(v / 1e12, 2)} T` : `Rp ${num(v / 1e9, 1)} M`)

/** Tabel satu blok: Uraian | Satuan | fase… | Total / nilai. `trace` = sel bisa diklik ke laci jejak. */
export function SummaryBlockTable({ s, block, trace = true, dense = false }: { s: Summary; block: SumBlock; trace?: boolean; dense?: boolean }) {
  const pad = dense ? 'py-0 leading-tight' : 'py-2'
  return (
    <table className={`w-full border-collapse ${dense ? 'text-[8.5pt]' : 'text-sm'}`}>
      <thead>
        <tr className="border-b border-hitam text-left">
          <th className={`${pad} pr-2 font-medium`}>Uraian</th>
          <th className={`${pad} pr-2 font-medium`}>Satuan</th>
          {s.phases.map((p) => (
            <th key={p.name} className={`${pad} pr-2 text-right font-medium`}>
              {p.name.charAt(0).toUpperCase() + p.name.slice(1)} <span className={`font-normal text-abu ${dense ? 'whitespace-nowrap' : ''}`}>th {p.start_year}–{p.end_year}</span>
            </th>
          ))}
          <th className={`${pad} text-right font-medium`}>Total / nilai</th>
        </tr>
      </thead>
      <tbody>
        {block.rows.map((r, i) => {
          const head = r.group && r.group !== block.rows[i - 1]?.group
          const same = r.agg === 'text' && r.total != null
          const cell = (v: number | string | null | undefined, phase?: number) => {
            const text = fmtCell(v, r.unit ?? '')
            if (!trace || !r.var || v == null) return text
            return <Tv v={r.var} ctx={rowCtx(s, r, phase)} value={valueLabel(text, r.unit ?? '')}>{text}</Tv>
          }
          return (
            <Fragment key={`${r.var}-${r.key}-${i}`}>
            {head && (
              <tr className="border-b border-garis">
                <td colSpan={s.phases.length + 3} className={`${dense ? 'pt-0.5 leading-tight' : 'pt-3 pb-0.5'} font-medium`}>{r.group}</td>
              </tr>
            )}
            <tr className="border-b border-garis align-top">
              <td className={`${pad} pr-2 ${r.group ? 'pl-3' : ''}`}>{r.item ?? r.label}</td>
              <td className={`${pad} pr-2 text-abu`}>{unitLabel(r.unit ?? '')}</td>
              {same ? (
                <td colSpan={s.phases.length + 1} className={`${pad} text-right`}>{cell(r.total)}</td>
              ) : (
                <>
                  {r.values.map((v, j) => <td key={j} className={`${pad} pr-2 text-right ${typeof v === 'number' ? 'font-mono' : ''}`}>{r.agg === 'value' ? '' : cell(v, j)}</td>)}
                  <td className={`${pad} text-right font-mono`}>{r.agg === 'sum' || r.agg === 'value' ? cell(r.total) : ''}</td>
                </>
              )}
            </tr>
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}

/** Cetak ringkas: satu baris per kelompok (flow / terminal), kolom per item, sel = nilai fase "P · M · P". */
export function PivotTable({ s, block }: { s: Summary; block: SumBlock }) {
  const groups = [...new Set(block.rows.map((r) => r.group ?? r.label))]
  const items = [...new Set(block.rows.map((r) => r.item ?? r.label))]
  const at = (g: string, it: string) => block.rows.find((r) => (r.group ?? r.label) === g && (r.item ?? r.label) === it)
  const units = (it: string) => [...new Set(block.rows.filter((r) => (r.item ?? r.label) === it).map((r) => unitLabel(r.unit ?? '')))]
  const text = (r: SumRow | undefined, mixed: boolean) => {
    if (!r) return ''
    const u = mixed ? ` ${unitLabel(r.unit ?? '')}` : ''
    if (r.agg === 'value' || (r.agg === 'text' && r.total != null)) return `${fmtCell(r.total, r.unit ?? '')}${u}`
    return `${r.values.map((v) => fmtCell(v, r.unit ?? '')).join(' · ')}${u}`
  }
  return (
    <table className="w-full border-collapse text-[8pt]">
      <thead>
        <tr className="border-b border-hitam text-left">
          <th className="py-0.5 pr-2 font-medium">{s.phases.map((p) => p.name.charAt(0).toUpperCase()).join(' · ')} = {s.phases.map((p) => `th ${p.end_year}`).join(' · ')}</th>
          {items.map((it) => {
            const u = units(it)
            return <th key={it} className="py-0.5 pr-2 text-right font-medium">{it}{u.length === 1 && u[0] ? <span className="font-normal text-abu"> {u[0]}</span> : null}</th>
          })}
        </tr>
      </thead>
      <tbody>
        {groups.map((g) => (
          <tr key={g} className="border-b border-garis">
            <td className="py-0.5 pr-2">{g}</td>
            {items.map((it) => <td key={it} className="py-0.5 pr-2 text-right font-mono whitespace-nowrap">{text(at(g, it), units(it).length > 1)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const KPI: { label: string; get: (k: Kpi) => number | string | undefined | null; fmt: (x: number) => string }[] = [
  { label: 'NPV biaya total', get: (k) => k.npv, fmt: T },
  { label: 'Σ TC nominal', get: (k) => k.tc_total, fmt: M },
  { label: 'Anuitas Rp/t', get: (k) => k.annuity.ton, fmt: (x) => `Rp ${num(x / 1e3, 0)} rb/t` },
  { label: 'Anuitas Rp/TEU', get: (k) => k.annuity.TEU, fmt: (x) => `Rp ${num(x / 1e6, 2)} jt/TEU` },
  { label: 'Investasi total', get: (k) => k.invest_total, fmt: M },
  { label: 'Total kapal th terakhir', get: (k) => k.ships_end, fmt: (x) => num(x) },
  { label: 'Tambatan th terakhir', get: (k) => Object.entries(k.berths_end).map(([t, n]) => `${t} ${num(n)}`).join(' / '), fmt: String },
  { label: 'Mode perairan', get: (k) => MODE_LABEL[k.waterside_mode] ?? k.waterside_mode, fmt: String },
]

/** Laporan untuk cetak / "Save as PDF" (±4 halaman A4): rangkuman, KPI skenario, tornado, asumsi kunci. */
export function ReportPrint({ s }: { s: Summary }) {
  const scen = s.scenarios?.results.filter((r) => r.ok && r.kpi) ?? []
  const tornado = (s.sensitivity?.rows ?? []).map((r) => ({
    label: r.label,
    low: r.delta_low_pct?.npv ?? null,
    high: r.delta_high_pct?.npv ?? null,
    lowLabel: `${num(r.low, 2)}${r.unit ? ` ${r.unit}` : ''}`,
    highLabel: `${num(r.high, 2)}${r.unit ? ` ${r.unit}` : ''}`,
    error: r.error,
  }))
  const keyAssumptions = s.assumptions.filter((a) => a.status !== 'dari_excel')
  const ident = s.blocks.find((b) => b.id === 'identitas')
  const identText = ident?.rows.filter((r) => r.var).map((r) => `${r.label.toLowerCase()} ${r.total ?? r.values.join(' / ')}`).join(' · ')
  const v2Part = (t: string) => (t.includes('v2:') ? t.slice(t.indexOf('v2:') + 3).trim() : t)
  return (
    <div className="report-print hidden flex-col gap-3 text-[9pt] print:flex">
      <header className="flex items-end justify-between border-b-2 border-hitam pb-1">
        <div className="flex flex-col">
          <span className="text-[15pt]">Rangkuman · {s.case_name}</span>
          <span className="text-abu">{s.location} · rencana: {s.plan_name ?? '–'}</span>
          {identText && <span className="text-[7.5pt] text-abu">{identText}</span>}
        </div>
        <span className="text-right text-abu">Vesper · engine v2 · {s.generated}</span>
      </header>
      <div className="grid grid-cols-4 gap-x-4 gap-y-1">
        {KPI.map((k) => {
          const v = k.get(s.kpi)
          return (
            <span key={k.label} className="flex flex-col">
              <span className="text-[7.5pt] text-abu">{k.label}</span>
              <span className="font-mono">{v == null ? '–' : typeof v === 'number' ? k.fmt(v) : v}</span>
            </span>
          )
        })}
      </div>
      <span className="text-[7.5pt] text-abu">Nilai fase = tahun terakhir fase (keadaan) atau Σ dalam fase (biaya, investasi; fase pertama termasuk tahun bangun). Rp dalam T (triliun) / M (miliar) / jt (juta).</span>
      {s.blocks.filter((b) => b.id !== 'identitas').map((b) => (
        <section key={b.id} className={`flex flex-col gap-0.5 ${b.rows.length <= 12 ? '[break-inside:avoid-page]' : ''}`}>
          <span className="text-[10.5pt] font-medium">{b.title}</span>
          {b.pivot ? <PivotTable s={s} block={b} /> : <SummaryBlockTable s={s} block={b} trace={false} dense />}
          {b.note && <span className="text-[7.5pt] text-abu">{b.note}</span>}
        </section>
      ))}
      <section className="flex flex-col gap-1 [break-inside:avoid-page]">
        <span className="text-[10.5pt] font-medium">Perbandingan skenario</span>
        {scen.length ? (
          <table className="w-full border-collapse text-[8.5pt]">
            <thead>
              <tr className="border-b border-hitam text-left">
                <th className="py-0.5 pr-2 font-medium">KPI</th>
                {scen.map((r) => <th key={r.id} className="py-0.5 pr-2 text-right font-medium">{r.name}</th>)}
              </tr>
            </thead>
            <tbody>
              {KPI.map((k) => (
                <tr key={k.label} className="border-b border-garis">
                  <td className="py-0.5 pr-2">{k.label}</td>
                  {scen.map((r) => {
                    const v = r.kpi ? k.get(r.kpi) : undefined
                    return <td key={r.id} className="py-0.5 pr-2 text-right font-mono">{v == null ? '–' : typeof v === 'number' ? k.fmt(v) : v}</td>
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <span className="text-abu">Belum dihitung di layar 11 (Hitung skenario).</span>
        )}
      </section>
      <section className="flex flex-col gap-1 [break-inside:avoid-page]">
        <span className="text-[10.5pt] font-medium">Sensitivitas NPV (rencana basis dikunci)</span>
        {tornado.length ? <TornadoSigned rows={tornado} halfWidth={170} /> : <span className="text-abu">Belum dihitung di layar 11 (Hitung sensitivitas).</span>}
      </section>
      <section className="columns-2 gap-x-5 text-[7.5pt] [&>span]:mb-0.5 [&>span]:block [&>span]:[break-inside:avoid]">
        <span className="text-[10.5pt] font-medium [column-span:all]">Asumsi kunci & selisih vs Excel K15</span>
        {keyAssumptions.map((a) => (
          <span key={a.id}><span className="font-medium">{a.topic}</span> ({a.status.replace('_', ' ')}): {a.text}</span>
        ))}
        <span className="pt-1 text-abu">Temuan audit yang menggeser angka rangkuman (perilaku v2; rincian Excel di lembar Asumsi & audit):</span>
        {s.audit.map((a) => (
          <span key={a.id}><span className="font-mono font-medium">{a.id}</span> {v2Part(a.text)}</span>
        ))}
      </section>
    </div>
  )
}
