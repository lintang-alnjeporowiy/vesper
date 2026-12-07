import { useEffect, useRef, useState } from 'react'
import type { Case, FieldError, TemplateIssue, TemplateQuestion } from '../api/case'
import { ImportQuestions } from '../components/ImportQuestions'
import { Badge, Button, Note, ScreenHeader, Section, Table } from '../components/ui'
import { ApiError, fetchCase, fetchCases, getTemplate, postTemplateImport, postTemplateResolve, postValidateCase } from '../api/client'
import type { TemplateImport } from '../api/case'
import { exportJson, saveBlob, today } from '../lib/report'
import { CASES, type CaseListItem } from '../mock/case'
import { usePlanner } from '../store'
import { SharedPanel, WorkspacePanel } from '../components/Workspace'
import { AdminPanel } from '../components/Admin'
import { useSession } from '../lib/session'

/** Hasil import terakhir: pesan + galat per field dari engine. */
interface ImportMsg {
  ok: boolean
  text: string
  errors?: { where: string; msg: string }[]
}

const fieldErrors = (list: FieldError[]) => list.map((e) => ({ where: e.loc.join('.'), msg: e.msg }))
const sheetErrors = (list: TemplateIssue[]) => list.map((e) => ({ where: `${e.sheet}${e.row ? `!${e.column ?? ''}${e.row}` : ''}`, msg: e.msg }))

export default function S00Beranda() {
  const caseData = usePlanner((s) => s.caseData)
  const setScreen = usePlanner((s) => s.setScreen)
  const fileRef = useRef<HTMLInputElement>(null)
  const [importMsg, setImportMsg] = useState<ImportMsg | null>(null)
  const openCase = usePlanner((s) => s.openCase)
  const multi = useSession((s) => s.mode === 'multi')
  const sessionBusy = useSession((s) => s.busy)
  // Daftar kasus dari API /cases (file di v2/cases); kasus yang belum diekstrak tetap dari daftar mock.
  // undefined = masih dimuat (jangan menampilkan teks "API tidak aktif" sesaat — temuan 18b), null = API mati.
  const [apiCases, setApiCases] = useState<CaseListItem[] | null | undefined>(undefined)
  useEffect(() => {
    let alive = true
    fetchCases()
      .then((items) => {
        if (!alive) return
        setApiCases(items.map((i) => ({ id: i.id, name: i.name, location: i.location ?? '–', status: i.status === 'siap' ? 'siap' : 'belum diekstrak', data: CASES.find((m) => m.id === i.id)?.data })))
      })
      .catch(() => alive && setApiCases(null))
    return () => {
      alive = false
    }
  }, [])
  const caseRows = apiCases ? [...apiCases, ...CASES.filter((m) => !apiCases.some((a) => a.id === m.id))] : CASES

  // Import JSON (Tahap 11): divalidasi engine (skema + integritas Case); API mati → cek bentuk dasar saja.
  const onImport = async (file: File) => {
    if (/\.xlsx$/i.test(file.name)) return onImportXlsx(file)
    let data: Partial<Case>
    try {
      data = JSON.parse(await file.text()) as Partial<Case>
    } catch (e) {
      setImportMsg({ ok: false, text: `Gagal import ${file.name}: bukan JSON (${(e as Error).message})` })
      return
    }
    try {
      const valid = await postValidateCase(data)
      openCase(valid)
      setImportMsg({ ok: true, text: `Terbuka: ${valid.meta.name} (${file.name}) — lolos validasi engine.` })
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        const errors = Array.isArray(e.detail) ? fieldErrors(e.detail as FieldError[]) : undefined
        setImportMsg({ ok: false, text: `Gagal import ${file.name}: file kasus tidak valid${errors ? ` (${errors.length} galat)` : `: ${e.message}`}. Kasus aktif tidak berubah.`, errors })
        return
      }
      if (!data.meta || !Array.isArray(data.flows) || !Array.isArray(data.ships)) {
        setImportMsg({ ok: false, text: `Gagal import ${file.name}: bukan file kasus (meta/flows/ships tidak ada).` })
        return
      }
      openCase(data as Case)
      setImportMsg({ ok: true, text: `Terbuka: ${data.meta.name} — API tidak aktif, belum divalidasi engine (galat muncul saat menghitung).` })
    }
  }

  // Tahap 12a / 14b: template Excel standar; data kurang ditanyakan di dialog lalu dikirim ulang dengan jawaban
  const [ask, setAsk] = useState<{ file: File; questions: TemplateQuestion[]; prev: Record<string, string> } | null>(null)
  const [askBusy, setAskBusy] = useState(false)
  const handleXlsx = (file: File, res: TemplateImport, prev: Record<string, string> = {}) => {
    if (!res.case) {
      setAsk({ file, questions: res.questions ?? [], prev })
      setImportMsg({ ok: true, text: `${file.name}: ${res.questions?.length ?? 0} data perlu dilengkapi — isi di dialog.` })
      return
    }
    setAsk(null)
    openCase(res.case)
    setImportMsg({ ok: true, text: `Terbuka: ${res.case.meta.name} (${file.name}) — template lolos validasi engine.${res.warnings?.length ? ` Peringatan: ${res.warnings.join('; ')}` : ''}` })
  }
  const xlsxError = (file: File, e: unknown) => {
    if (e instanceof ApiError && e.status === 422) {
      const errors = Array.isArray(e.detail) ? sheetErrors(e.detail as TemplateIssue[]) : undefined
      setImportMsg({ ok: false, text: `Gagal import ${file.name}${errors ? ` (${errors.length} galat)` : `: ${e.message}`}. Kasus aktif tidak berubah.`, errors })
    } else {
      setImportMsg({ ok: false, text: `Gagal import ${file.name}: template Excel dibaca engine, API tidak aktif.` })
    }
  }
  const resolve = async (answers: Record<string, unknown>, raw: Record<string, string>) => {
    if (!ask) return
    setAskBusy(true)
    try {
      handleXlsx(ask.file, await postTemplateResolve(ask.file, answers), raw)
    } catch (e) {
      setAsk(null)
      xlsxError(ask.file, e)
    } finally {
      setAskBusy(false)
    }
  }
  const onImportXlsx = async (file: File) => {
    try {
      handleXlsx(file, await postTemplateImport(file))
    } catch (e) {
      xlsxError(file, e)
    }
  }
  // Tahap 12b: buka kasus dari daftar (API /cases/{id}; API mati → data mock bila ada)
  const openListed = async (r: CaseListItem) => {
    try {
      const c = await fetchCase(r.id)
      openCase(c)
      setImportMsg({ ok: true, text: `Terbuka: ${c.meta.name} (cases/${r.id}.json).` })
    } catch (e) {
      if (r.data) {
        openCase(r.data)
        setImportMsg({ ok: true, text: `Terbuka: ${r.data.meta.name} — API tidak aktif, dari data bawaan web.` })
      } else {
        setImportMsg({ ok: false, text: `Kasus ${r.id} tidak bisa dibuka: ${e instanceof Error ? e.message : String(e)}` })
      }
    }
  }
  const [tplBusy, setTplBusy] = useState(false)
  const downloadTemplate = async () => {
    setTplBusy(true)
    try {
      saveBlob(await getTemplate(), `vesper-template_${today()}.xlsx`)
    } catch (e) {
      setImportMsg({ ok: false, text: `Template tidak bisa diunduh: ${e instanceof Error ? e.message : String(e)}` })
    } finally {
      setTplBusy(false)
    }
  }

  const stats = [
    { label: 'Tenant', value: caseData.tenants.length },
    { label: 'Flow', value: caseData.flows.length },
    { label: 'Kapal', value: caseData.ships.length },
    { label: 'Asumsi', value: caseData.assumptions?.length ?? 0, red: true },
  ]

  return (
    <>
      <ScreenHeader
        step={0}
        kind="beranda"
        title="Kasus perencanaan"
        lead="Satu kasus = satu kawasan industri dengan tenant, pelabuhan, kandidat kapal, dan alat. Buka kasus contoh untuk mulai."
        actions={
          <>
            <Button variant="tipis" onClick={() => void downloadTemplate()} disabled={tplBusy}>{tplBusy ? 'Menyiapkan…' : 'Unduh template Excel'}</Button>
            <Button onClick={() => fileRef.current?.click()}>Import file</Button>
            <Button variant="utama" onClick={() => usePlanner.getState().setWizardOpen(true)}>Kasus baru</Button>
          </>
        }
      />
      {ask && <ImportQuestions file={ask.file.name} questions={ask.questions} prev={ask.prev} busy={askBusy} onCancel={() => { setAsk(null); setImportMsg({ ok: false, text: `Import ${ask.file.name} dibatalkan. Kasus aktif tidak berubah.` }) }} onSubmit={(a, raw) => void resolve(a, raw)} />}
      <input ref={fileRef} type="file" accept="application/json,.json,.xlsx" hidden onChange={(e) => e.target.files?.[0] && onImport(e.target.files[0])} />
      {importMsg && (
        <div className="flex flex-col gap-1">
          <span className={`text-[13px] ${importMsg.ok ? 'text-abu' : 'text-merah'}`}>{importMsg.text}</span>
          {importMsg.errors?.slice(0, 12).map((er, i) => (
            <span key={i} className="text-[13px]"><span className="font-mono">{er.where}</span> — {er.msg}</span>
          ))}
          {(importMsg.errors?.length ?? 0) > 12 && <Note>… {(importMsg.errors?.length ?? 0) - 12} galat lain</Note>}
        </div>
      )}

      <div className="flex w-full flex-col gap-6 border-y border-garis py-6 lg:flex-row lg:gap-8">
        <div className="flex grow flex-col gap-2">
          <div className="flex items-center gap-2">
            <h2 className="m-0 text-xl font-normal">{caseData.meta.name.replace('—', '·')}</h2>
            <Badge kind="aktif">terbuka</Badge>
          </div>
          <span className="text-sm">{caseData.meta.kek_port_name}, {caseData.meta.location}</span>
          <Note>{caseData.meta.description}</Note>
          <div className="flex gap-2 pt-2">
            <Button variant="utama" size="sm" onClick={() => setScreen(1)}>Lanjutkan</Button>
            <Button size="sm" disabled>Duplikat</Button>
            <Button variant="tipis" size="sm" onClick={exportJson}>Export JSON</Button>
          </div>
        </div>
        <div className="flex w-full shrink-0 lg:w-[420px]">
          {stats.map((s) => (
            <div key={s.label} className="flex grow basis-0 flex-col gap-1 border-l border-garis px-3">
              <span className="text-[13px] text-abu">{s.label}</span>
              <span className={`font-mono text-[28px] leading-none ${s.red ? 'text-merah' : ''}`}>{s.value}</span>
            </div>
          ))}
        </div>
      </div>

      {multi && <WorkspacePanel />}
      {multi && <SharedPanel />}

      <Section title={multi ? 'Kasus contoh (baca saja)' : 'Semua kasus'}>
        <Table<CaseListItem>
          rowKey={(r) => r.id}
          rows={caseRows}
          selected={(r) => r.id === caseData.meta.id}
          columns={[
            { key: 'n', head: 'Kasus', width: 200, render: (r) => r.name },
            { key: 'l', head: 'Lokasi', width: 180, render: (r) => r.location },
            { key: 'f', head: 'Tenant/flow', width: 100, mono: true, render: (r) => (r.data ? `${r.data.tenants.length} / ${r.data.flows.length}` : '–') },
            { key: 's', head: 'Status', width: 160, render: (r) => (r.status === 'siap' ? <Badge kind="input">input lengkap</Badge> : <Badge kind="asumsi">belum diekstrak</Badge>) },
            { key: 'd', head: 'Diekstrak', width: 120, mono: true, render: (r) => <span className="text-[13px] text-abu">{r.data?.meta.extracted_at ?? '–'}</span> },
            {
              key: 'o',
              head: '',
              render: (r) =>
                r.id === caseData.meta.id && !multi ? (
                  <span className="text-[13px] text-abu">terbuka</span>
                ) : r.status === 'siap' ? (
                  <span className="flex gap-1.5">
                    <Button size="sm" onClick={() => void openListed(r)}>
                      Buka
                    </Button>
                    {multi && <Button size="sm" variant="tipis" disabled={sessionBusy} onClick={() => void useSession.getState().duplicate(r.id)}>Duplikat</Button>}
                  </span>
                ) : null,
            },
          ]}
        />
        <Note>{apiCases ? 'Kasus berstatus siap dibaca dari API /cases (folder v2/cases).' : apiCases === undefined ? 'Memuat daftar kasus dari API…' : 'API tidak aktif: daftar kasus dari mock.'} K21 dan K24 diekstrak lewat template standar (Tahap 12b–12c). K7 (hub-spoke) di luar cakupan.</Note>
      </Section>

      <div className="flex w-full gap-8 max-sm:flex-col max-sm:gap-4">
        <div className="flex min-w-0 grow basis-0 flex-col gap-2 rounded-kontrol border border-garis p-6">
          <span className="text-base font-medium">Import dari JSON</span>
          <Note>File kasus sesuai case.schema.json (termasuk skenario), divalidasi engine lewat API /cases/validate; galat ditampilkan per field.</Note>
          <span className="font-mono text-[13px] break-words">k15-batam.json · k21-gresik.json · k24-palu.json</span>
        </div>
        <div className="flex min-w-0 grow basis-0 flex-col gap-2 rounded-kontrol border border-garis p-6">
          <span className="text-base font-medium">Import dari Excel (template standar)</span>
          <Note>Template versi 2: isi 4 sheet inti (Tenant & muatan, Pelabuhan, Kapal, Alat BM) + Parameter; sheet lain opsional. Data yang kurang ditanyakan di dialog saat import. Workbook kelompok berformat bebas dipindahkan ke template lebih dulu (K21/K24: tools/extract_k21.py, extract_k24.py).</Note>
          <span className="font-mono text-[13px]">vesper-template_*.xlsx</span>
        </div>
      </div>
      {multi && <AdminPanel />}
    </>
  )
}
