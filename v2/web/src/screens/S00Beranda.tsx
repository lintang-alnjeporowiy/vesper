import { useEffect, useRef, useState } from 'react'
import type { Case, FieldError, TemplateIssue } from '../api/case'
import { Badge, Button, Note, ScreenHeader, Section, Table } from '../components/ui'
import { ApiError, fetchCases, getTemplate, postTemplateImport, postValidateCase } from '../api/client'
import { exportJson, saveBlob, today } from '../lib/report'
import { CASES, type CaseListItem } from '../mock/case'
import { usePlanner } from '../store'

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
  // Daftar kasus dari API /cases (file di v2/cases); kasus yang belum diekstrak tetap dari daftar mock.
  const [apiCases, setApiCases] = useState<CaseListItem[] | null>(null)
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

  // Tahap 12a: template Excel standar (bukan workbook kelompok berformat bebas)
  const onImportXlsx = async (file: File) => {
    try {
      const res = await postTemplateImport(file)
      openCase(res.case)
      setImportMsg({ ok: true, text: `Terbuka: ${res.case.meta.name} (${file.name}) — template lolos validasi engine.${res.warnings?.length ? ` Peringatan: ${res.warnings.join('; ')}` : ''}` })
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        const errors = Array.isArray(e.detail) ? sheetErrors(e.detail as TemplateIssue[]) : undefined
        setImportMsg({ ok: false, text: `Gagal import ${file.name}${errors ? ` (${errors.length} galat)` : `: ${e.message}`}. Kasus aktif tidak berubah.`, errors })
      } else {
        setImportMsg({ ok: false, text: `Gagal import ${file.name}: template Excel dibaca engine, API tidak aktif.` })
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
            <Button variant="utama" disabled>Kasus baru</Button>
          </>
        }
      />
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

      <div className="flex w-full gap-8 border-y border-garis py-6">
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
        <div className="flex w-[420px] shrink-0">
          {stats.map((s) => (
            <div key={s.label} className="flex grow basis-0 flex-col gap-1 border-l border-garis px-3">
              <span className="text-[13px] text-abu">{s.label}</span>
              <span className={`font-mono text-[28px] leading-none ${s.red ? 'text-merah' : ''}`}>{s.value}</span>
            </div>
          ))}
        </div>
      </div>

      <Section title="Semua kasus">
        <Table<CaseListItem>
          rowKey={(r) => r.id}
          rows={caseRows}
          selected={(r) => r.id === caseData.meta.id}
          columns={[
            { key: 'n', head: 'Kasus', width: 200, render: (r) => r.name },
            { key: 'l', head: 'Lokasi', width: 180, render: (r) => r.location },
            { key: 'f', head: 'Tenant/flow', width: 100, mono: true, render: (r) => (r.data ? `${r.data.tenants.length} / ${r.data.flows.length}` : '–') },
            { key: 's', head: 'Status', width: 160, render: (r) => (r.status === 'siap' ? <Badge kind="input">input lengkap</Badge> : <Badge kind="asumsi">belum diekstrak</Badge>) },
            { key: 'd', head: 'Diekstrak', mono: true, render: (r) => <span className="text-[13px] text-abu">{r.data?.meta.extracted_at ?? '–'}</span> },
          ]}
        />
        <Note>{apiCases ? 'Kasus berstatus siap dibaca dari API /cases (folder v2/cases).' : 'API tidak aktif: daftar kasus dari mock.'} K21 dan K24 menjadi uji lanjutan di tahap 12. K7 (hub-spoke) di luar cakupan.</Note>
      </Section>

      <div className="flex w-full gap-8">
        <div className="flex grow basis-0 flex-col gap-2 rounded-kontrol border border-garis p-6">
          <span className="text-base font-medium">Import dari JSON</span>
          <Note>File kasus sesuai case.schema.json. Untuk sekarang hanya dicek bentuk dasarnya; validasi penuh lewat API menyusul.</Note>
          <span className="font-mono text-[13px]">k15-batam.json</span>
        </div>
        <div className="flex grow basis-0 flex-col gap-2 rounded-kontrol border border-garis p-6">
          <span className="text-base font-medium">Import dari Excel TPT</span>
          <Note>Workbook dengan sheet Model, Muatan, Data Kapal. Pemetaan sel dibuat per kasus (tahap 11).</Note>
          <span className="font-mono text-[13px] text-abu">belum tersedia</span>
        </div>
      </div>
    </>
  )
}
