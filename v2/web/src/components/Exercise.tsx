// Tahap 15: panel soal latihan (layar 1). Kunci jawaban dihitung engine dari kasus asli saat diminta, per bagian.
import { useMemo, useState } from 'react'
import type { Exercise, ExerciseKey, ExerciseQuestion, KeyItem } from '../api/case'
import { fetchExerciseKey } from '../api/client'
import { runHeavy } from '../lib/jobs'
import { rp } from '../lib/engine'
import { num, pct } from '../lib/format'
import type { TraceCtx } from '../lib/registry'
import { usePlanner } from '../store'
import { Badge, Button, Note } from './ui'

type Part = 'A' | 'B'
type KeyState = { status: 'idle' } | { status: 'loading' } | { status: 'ok'; key: ExerciseKey } | { status: 'error'; msg: string }

function show(it: KeyItem): string {
  const v = it.value
  if (v === null || v === undefined) return '–'
  if (typeof v === 'string') return v
  if (it.kind === 'rupiah') return rp(v)
  if (it.kind === 'percent') return pct(v, 2)
  const digits = Math.abs(v - Math.round(v)) < 1e-6 ? 0 : Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 10 ? 1 : Math.abs(v) >= 1 ? 2 : 3
  const unit = it.unit && it.unit !== '—' && it.unit !== '-' ? ` ${it.unit}` : ''
  return `${num(v, digits)}${unit}`
}

/** Konteks laci jejak untuk jawaban bernilai variabel registry. */
function traceCtx(q: ExerciseQuestion, flows: Set<string>): TraceCtx | null {
  const a = q.answer
  if (a.kind !== 'value') return null
  const ctx: TraceCtx = {}
  if (flows.has(a.key)) ctx.flow = a.key
  else if (a.key !== 'total' && a.key !== 'site' && a.key !== 'ton' && a.key !== 'TEU') ctx.terminal = a.key
  if (a.year) ctx.year = a.year
  return ctx
}

export function ExercisePanel({ ex, caseId }: { ex: Exercise; caseId: string }) {
  const [keys, setKeys] = useState<Record<Part, KeyState>>({ A: { status: 'idle' }, B: { status: 'idle' } })
  const showTrace = usePlanner((s) => s.showTrace)
  const flowList = usePlanner((s) => s.caseData.flows)
  const flows = useMemo(() => new Set(flowList.map((f) => f.id)), [flowList])
  const edited = usePlanner((s) => Object.keys(s.dirty).length > 0 || s.activeScenario !== null)

  const load = async (part: Part) => {
    setKeys((k) => ({ ...k, [part]: { status: 'loading' } }))
    try {
      // Bagian B (optimasi) lewat antrean di mode multi; Bagian A ringan → langsung
      const key = part === 'B' ? await runHeavy<ExerciseKey>('exercise_key', { case_id: caseId, part }, () => fetchExerciseKey(caseId, part)) : await fetchExerciseKey(caseId, part)
      setKeys((k) => ({ ...k, [part]: { status: 'ok', key } }))
    } catch (e) {
      setKeys((k) => ({ ...k, [part]: { status: 'error', msg: e instanceof Error ? e.message : String(e) } }))
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <span className="text-base font-medium">{ex.title}</span>
        {ex.brief.map((p, i) => (
          <p key={i} className="m-0 max-w-[880px] text-sm leading-relaxed">{p}</p>
        ))}
      </div>
      <div className="flex flex-col gap-1.5">
        <span className="border-b border-hitam pb-1.5 text-sm font-semibold">Data yang diberikan</span>
        <ul className="m-0 flex max-w-[880px] flex-col gap-1 pl-5 text-sm">
          {ex.given.map((g, i) => <li key={i}>{g}</li>)}
        </ul>
      </div>
      {(['A', 'B'] as const).map((part) => {
        const qs = ex.questions.filter((q) => q.part === part)
        if (!qs.length) return null
        const st = keys[part]
        const items = st.status === 'ok' ? Object.fromEntries(st.key.items.map((it) => [it.id, it])) : {}
        return (
          <div key={part} className="flex flex-col gap-0">
            <div className="flex flex-wrap items-center gap-3 border-b border-hitam pb-1.5">
              <span className="min-w-0 grow text-sm font-semibold">{ex.parts[part] ?? `Bagian ${part}`}</span>
              {st.status === 'ok' ? (
                <span className="flex items-center gap-2 text-[13px] text-abu">
                  <Badge kind="dihitung">kunci dihitung engine</Badge>
                  <button type="button" onClick={() => setKeys((k) => ({ ...k, [part]: { status: 'idle' } }))} className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">sembunyikan</button>
                </span>
              ) : (
                <Button size="sm" onClick={() => void load(part)} disabled={st.status === 'loading'}>
                  {st.status === 'loading' ? (part === 'B' ? 'Menjalankan optimasi…' : 'Menghitung…') : `Lihat kunci Bagian ${part}`}
                </Button>
              )}
            </div>
            <ol className="m-0 flex list-none flex-col p-0">
              {qs.map((q) => {
                const it = items[q.id] as KeyItem | undefined
                const ctx = traceCtx(q, flows)
                return (
                  <li key={q.id} className="flex flex-col gap-1.5 border-b border-garis py-2.5 md:flex-row md:items-start md:gap-4">
                    <span className="flex min-w-0 grow gap-2 text-sm">
                      <span className="w-7 shrink-0 font-mono text-[13px] text-abu">{q.id}</span>
                      <span className="flex min-w-0 flex-col gap-0.5">
                        <span>{q.text}</span>
                        {q.hint && <span className="text-[13px] text-abu">{q.hint}</span>}
                      </span>
                    </span>
                    {it && (
                      <span className="flex shrink-0 flex-col gap-1 pl-9 md:w-[300px] md:items-end md:pl-0 md:text-right">
                        {it.error ? (
                          <span className="text-[13px] text-merah">{it.error}</span>
                        ) : ctx && q.answer.kind === 'value' ? (
                          <button type="button" onClick={() => showTrace((q.answer as { var: string }).var, ctx, show(it), { open: true })} className="cursor-pointer border-0 bg-transparent p-0 text-left font-mono text-sm text-hitam underline decoration-dotted md:text-right" title="buka jejak variabel">
                            {show(it)}
                          </button>
                        ) : (
                          <span className="font-mono text-sm">{show(it)}</span>
                        )}
                        {(it.audit?.length || q.excel_note) ? (
                          <span className="flex flex-wrap gap-1 md:justify-end">
                            {it.audit?.map((a) => <Badge key={a} kind="audit">{a}</Badge>)}
                          </span>
                        ) : null}
                        {q.excel_note && <span className="text-[13px] text-abu">{q.excel_note}</span>}
                      </span>
                    )}
                  </li>
                )
              })}
            </ol>
            {st.status === 'error' && <span role="status" className="pt-2 text-[13px] text-merah">Kunci tidak bisa dihitung: {st.msg} (API aktif?)</span>}
            {st.status === 'ok' && (
              <Note>
                Dasar: {st.key.source}; dihitung dari kasus asli cases/{caseId}.json dalam {num(st.key.seconds, 1)} s.
                {edited ? ' Kasus kerja Anda sedang diubah/skenario dimuat — kunci tidak mengikuti editan.' : ''}
              </Note>
            )}
          </div>
        )
      })}
      <Note>Soal ditulis ulang dari data kasus (bukan kutipan laporan kelompok). Badge A# = temuan audit yang membuat angka engine bisa berbeda dari workbook kelompok (SPEC §11).</Note>
    </div>
  )
}
