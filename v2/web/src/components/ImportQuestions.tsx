// Tahap 14b: dialog "Lengkapi data import" — pertanyaan data kurang dari engine (template Excel versi 2).
// Wajib = harus diisi; disarankan = sudah berisi usulan (boleh diubah / dikosongkan).
import { useEffect, useRef, useState } from 'react'
import type { TemplateQuestion } from '../api/case'
import { Badge, Button, Note } from './ui'

type Answers = Record<string, string>

const initial = (qs: TemplateQuestion[], prev: Answers): Answers =>
  Object.fromEntries(qs.map((q) => [q.id, prev[q.id] ?? (q.suggested == null ? '' : String(q.suggested))]))

/** Nilai jawaban siap kirim: angka untuk kolom num/int, daftar untuk kolom list. */
function value(q: TemplateQuestion, raw: string): unknown {
  const t = raw.trim()
  if (t === '') return ''
  if (q.kind === 'num' || q.kind === 'int') {
    const n = Number(t.replace(/\s/g, '').replace(',', '.'))
    return Number.isFinite(n) ? n : t
  }
  if (q.kind === 'list') return t.split(';').map((x) => x.trim()).filter(Boolean)
  if (q.kind === 'bool') return t === 'ya'
  return t
}

export function ImportQuestions(props: { file: string; questions: TemplateQuestion[]; busy: boolean; prev: Answers; onCancel: () => void; onSubmit: (answers: Record<string, unknown>, raw: Answers) => void }) {
  const [ans, setAns] = useState<Answers>(() => initial(props.questions, props.prev))
  const first = useRef<HTMLInputElement | HTMLSelectElement | null>(null)
  const cancel = useRef(props.onCancel)
  useEffect(() => {
    cancel.current = props.onCancel
  })
  useEffect(() => first.current?.focus(), []) // fokus awal sekali saja (bukan tiap ketikan)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && cancel.current()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const wajib = props.questions.filter((q) => q.level === 'wajib')
  const kurang = wajib.filter((q) => !ans[q.id]?.trim()).length
  const sheets = [...new Set(props.questions.map((q) => q.sheet))]
  const submit = () => props.onSubmit(Object.fromEntries(props.questions.map((q) => [q.id, value(q, ans[q.id] ?? '')])), { ...props.prev, ...ans })

  let firstSet = false
  const ref = (el: HTMLInputElement | HTMLSelectElement | null) => {
    if (el && !firstSet) {
      first.current = el
      firstSet = true
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-hitam/40 p-4 md:p-10">
      <div role="dialog" aria-modal="true" aria-labelledby="iq-judul" className="flex w-full max-w-[720px] flex-col gap-4 rounded-kontrol border border-garis bg-white p-5 shadow-[0_8px_32px_rgba(0,0,0,0.25)] md:p-6">
        <div className="flex flex-col gap-1">
          <h2 id="iq-judul" className="m-0 text-xl font-normal">Lengkapi data import</h2>
          <Note>
            {props.file}: {wajib.length} wajib, {props.questions.length - wajib.length} disarankan. Isian ini sama dengan mengetik di sel template; nilai usulan sudah terisi dan boleh diubah atau dikosongkan.
          </Note>
        </div>
        <form
          className="flex flex-col gap-5"
          onSubmit={(e) => {
            e.preventDefault()
            if (!kurang) submit()
          }}
        >
          {sheets.map((sh) => (
            <fieldset key={sh} className="m-0 flex flex-col gap-0 border-0 p-0">
              <legend className="pb-1.5 text-[13px] font-medium text-abu">Sheet {sh}</legend>
              {props.questions
                .filter((q) => q.sheet === sh)
                .map((q) => {
                  const id = `iq-${q.id.replace(/[^a-zA-Z0-9]/g, '-')}`
                  const empty = !ans[q.id]?.trim()
                  return (
                    <div key={q.id} className="flex flex-col gap-1.5 border-t border-garis py-2.5 sm:flex-row sm:items-start sm:gap-4">
                      <label htmlFor={id} className="flex min-w-0 grow flex-col gap-0.5">
                        <span className="flex flex-wrap items-center gap-1.5 text-sm">
                          {q.level === 'wajib' ? <Badge kind="asumsi">wajib</Badge> : <Badge kind="placeholder">disarankan</Badge>}
                          {q.label}
                          {q.column && q.row ? <span className="font-mono text-[13px] text-abu">{q.column}{q.row}</span> : null}
                        </span>
                        {q.reason && <span className="text-[13px] text-abu">{q.reason}</span>}
                      </label>
                      <span className="flex shrink-0 items-center gap-1.5 sm:w-[220px]">
                        {q.kind === 'choice' && q.choices ? (
                          <select
                            id={id}
                            ref={ref}
                            value={ans[q.id] ?? ''}
                            onChange={(e) => setAns({ ...ans, [q.id]: e.target.value })}
                            aria-invalid={q.level === 'wajib' && empty}
                            className="h-8 w-full rounded-kontrol border border-garis bg-white px-2 text-sm text-hitam"
                          >
                            <option value="">{q.level === 'wajib' ? '— pilih —' : '(biarkan kosong)'}</option>
                            {q.choices.map((c) => <option key={c} value={c}>{c}</option>)}
                          </select>
                        ) : (
                          <input
                            id={id}
                            ref={ref}
                            inputMode={q.kind === 'num' || q.kind === 'int' ? 'decimal' : undefined}
                            value={ans[q.id] ?? ''}
                            onChange={(e) => setAns({ ...ans, [q.id]: e.target.value })}
                            placeholder={q.level === 'wajib' ? 'isi' : '(kosong)'}
                            aria-invalid={q.level === 'wajib' && empty}
                            className={`h-8 w-full rounded-kontrol border bg-white px-2 font-mono text-sm text-hitam ${q.level === 'wajib' && empty ? 'border-merah' : 'border-garis'}`}
                          />
                        )}
                        {q.unit && <span className="shrink-0 font-mono text-[13px] text-abu">{q.unit}</span>}
                      </span>
                    </div>
                  )
                })}
            </fieldset>
          ))}
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-garis pt-4">
            {kurang > 0 && <span role="status" className="grow text-[13px] text-merah">{kurang} data wajib belum diisi</span>}
            <Button variant="tipis" onClick={props.onCancel}>Batal</Button>
            <button type="submit" disabled={kurang > 0 || props.busy} className="inline-flex h-9 cursor-pointer items-center rounded-kontrol border-0 bg-hitam px-4 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40">
              {props.busy ? 'Mengimpor…' : 'Impor dengan isian ini'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
