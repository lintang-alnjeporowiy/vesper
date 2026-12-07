// Tahap 17a: ruang kerja multi-user — status simpan di bar atas & panel "Ruang kerja saya" di layar 0.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { WsCase, WsShare, WsVersion } from '../api/case'
import { meDelete, meExport, wsDelete, wsDuplicate, wsList, wsShareAdd, wsShareRemove, wsShared, wsShares, wsVersions } from '../api/client'
import { saveBlob } from '../lib/report'
import { useLink, useSession, useUnsaved } from '../lib/session'
import { cancelActive, useJobs } from '../lib/jobs'
import { CASES } from '../mock/case'
import { usePlanner } from '../store'
import { Badge, Button, ChipDot, Note, Section, StatusChip, Table, type ChipTone } from './ui'

const when = (iso: string) => new Date(iso).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' })

/** Bar atas (mode multi): kasus tertaut, versi, tersimpan/belum, Simpan (+ catatan versi), pengguna & Keluar. */
export function WsBar() {
  const me = useSession((s) => s.me)
  const busy = useSession((s) => s.busy)
  const link = useLink()
  const unsaved = useUnsaved()
  const meta = usePlanner((s) => s.caseData.meta)
  const [open, setOpen] = useState(false)
  const [menu, setMenu] = useState(false)
  const [note, setNote] = useState('')
  const [delAsk, setDelAsk] = useState(false)
  const [delEmail, setDelEmail] = useState('')
  const [menuMsg, setMenuMsg] = useState<string | null>(null)
  const noteRef = useRef<HTMLInputElement>(null)
  useEffect(() => { if (open) noteRef.current?.focus() }, [open])
  if (!me) return null
  const save = async () => {
    const s = useSession.getState()
    const ok = link ? await s.saveVersion(note.trim()) : await s.saveNew(CASES.some((c) => c.id === meta.id) ? `contoh:${meta.id}` : 'baru')
    if (ok) { setOpen(false); setNote('') }
  }
  const viewer = link?.role === 'viewer'
  // chip ringkas; keterangan lengkap saat hover/fokus
  const chip: { tone: ChipTone; label: string; detail: ReactNode } = viewer && link
    ? { tone: 'info', label: `Baca saja · v${link.viewing ?? link.head}`, detail: <><b>Dibagikan oleh {link.ownerName ?? 'pemilik'} — baca saja.</b> Perubahan tidak bisa disimpan{link.canDuplicate ? '; Duplikat untuk menyalinnya ke ruang kerja Anda.' : ' (pemilik tidak mengizinkan duplikat).'}</> }
    : link?.viewing
      ? { tone: 'info', label: `Lihat v${link.viewing}`, detail: <><b>Melihat versi lama v{link.viewing}</b> dari “{link.name}” (terbaru v{link.head}). Simpan untuk menjadikannya versi {link.head + 1}; riwayat tidak ditimpa.</> }
      : link && unsaved
        ? { tone: 'buruk', label: `v${link.head} · berubah`, detail: <><b>Ada perubahan belum disimpan</b> atas v{link.head} “{link.name}” — dijaga otomatis sebagai draft. Simpan untuk menjadikannya versi {link.head + 1}.</> }
        : link
          ? { tone: 'ok', label: `v${link.head} tersimpan`, detail: <><b>Tersimpan</b> di ruang kerja sebagai “{link.name}” versi {link.head}.</> }
          : { tone: 'buruk', label: 'Belum disimpan', detail: <><b>Kasus ini belum ada di ruang kerja Anda</b> (contoh atau import). Simpan untuk menyimpannya sebagai kasus baru (versi 1); sebelum itu perubahan hanya ada di browser ini.</> }
  const duplicateShared = async () => {
    if (!link) return
    try {
      const r = await wsDuplicate(link.id)
      await useSession.getState().openWs(r.id)
    } catch (e) {
      useSession.getState().setMsg({ ok: false, text: `Gagal menduplikat: ${e instanceof Error ? e.message : String(e)}` })
    }
  }
  const exportData = async () => {
    try {
      const { blob, name } = await meExport()
      saveBlob(blob, name)
      setMenuMsg('Arsip data diunduh.')
    } catch (e) {
      setMenuMsg(`Ekspor gagal: ${e instanceof Error ? e.message : String(e)}`)
    }
  }
  const deleteAccount = async () => {
    try {
      await meDelete(delEmail.trim())
      await useSession.getState().logout().catch(() => undefined)
    } catch (e) {
      setMenuMsg(e instanceof Error ? e.message : String(e))
    }
  }
  const saveAction = viewer ? (
    <span title={link?.canDuplicate ? 'Salin ke ruang kerja saya untuk mengubahnya' : 'Pemilik tidak mengizinkan duplikat'} className="contents">
      <Button size="sm" variant="tipis" onClick={() => { setMenu(false); void duplicateShared() }} disabled={busy || !link?.canDuplicate}>Duplikat</Button>
    </span>
  ) : (
    <span title={link ? 'Simpan sebagai versi baru' : 'Simpan ke ruang kerja (kasus baru)'} className="contents">
      <Button size="sm" variant="tipis" onClick={() => { setMenu(false); if (link) setOpen((v) => !v); else void save() }} disabled={busy || (!!link && !unsaved && !link.viewing)}>Simpan</Button>
    </span>
  )
  // layar < 768 px: status, Simpan/Duplikat, dan akun digabung di satu tombol menu agar bar atas muat
  const pop = 'absolute top-10 right-0 z-40 flex flex-col gap-2 rounded-kontrol border border-garis bg-white p-3 text-[13px] shadow-[0_4px_16px_rgba(0,0,0,0.15)] max-md:fixed max-md:inset-x-3 max-md:top-16 max-md:w-auto'
  return (
    <span className="relative flex items-center gap-2">
      <span className="contents max-md:hidden">
        <StatusChip tone={chip.tone} label={chip.label} detail={chip.detail} hideLabel="2xl" />
        {saveAction}
      </span>
      {open && link && (
        <span className={`${pop} w-72`}>
          <label className="flex flex-col gap-1 text-[13px]">
            Catatan versi {link.head + 1} <span className="text-abu">(opsional)</span>
            <input ref={noteRef} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void save(); if (e.key === 'Escape') setOpen(false) }} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam" />
          </label>
          <span className="flex justify-end gap-2">
            <Button size="sm" variant="tipis" onClick={() => setOpen(false)}>Batal</Button>
            <Button size="sm" variant="utama" onClick={() => void save()} disabled={busy}>{busy ? 'Menyimpan…' : 'Simpan versi'}</Button>
          </span>
        </span>
      )}
      <button type="button" aria-haspopup="dialog" aria-expanded={menu} aria-label={`Menu akun ${me.name} · ${chip.label}`} onClick={() => setMenu((v) => !v)} title={me.email} className="flex h-8 cursor-pointer items-center gap-1 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam md:max-w-[90px] 2xl:max-w-[120px]">
        <ChipDot tone={chip.tone} className="md:hidden" />
        <span aria-hidden="true" className="font-medium md:hidden">{(me.name.trim()[0] ?? '?').toUpperCase()}</span>
        <span className="truncate max-md:hidden">{me.name}</span><span aria-hidden="true">▾</span>
      </button>
      {menu && (
        <span role="dialog" aria-label="Menu akun" className={`${pop} w-60`}>
          <span className="flex flex-col gap-1.5 border-b border-garis pb-2 md:hidden">
            <span className="flex items-center gap-1.5 font-medium"><ChipDot tone={chip.tone} />{chip.label}</span>
            <span className="text-abu">{chip.detail}</span>
            {saveAction}
          </span>
          <span className="flex flex-col"><span>{me.name}</span><span className="text-abu">{me.email}{me.role === 'admin' ? ' · admin' : ''}</span></span>
          <Button size="sm" variant="tipis" onClick={() => void exportData()}>Ekspor data saya (JSON)</Button>
          {delAsk ? (
            <span className="flex flex-col gap-1.5 border-t border-garis pt-2">
              <label className="flex flex-col gap-1">Hapus akun permanen — ketik email Anda:
                <input value={delEmail} onChange={(e) => setDelEmail(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam" />
              </label>
              <span className="text-abu">Semua kasus, versi, dan hasil ikut terhapus; ekspor data dulu bila perlu.</span>
              <span className="flex gap-1.5"><Button size="sm" variant="tipis" onClick={() => { setDelAsk(false); setDelEmail('') }}>Batal</Button><Button size="sm" onClick={() => void deleteAccount()} disabled={delEmail.trim().toLowerCase() !== me.email}>Hapus akun</Button></span>
            </span>
          ) : (
            <Button size="sm" variant="tipis" onClick={() => setDelAsk(true)}>Hapus akun…</Button>
          )}
          {menuMsg && <span role="status" className="text-abu">{menuMsg}</span>}
          <Button size="sm" variant="tipis" onClick={() => void useSession.getState().logout()}>Keluar</Button>
        </span>
      )}
    </span>
  )
}

/** Bar atas (mode multi): job hitung berat aktif — posisi antrean / detik berjalan, Batal (proses di server dihentikan).
 *  Di layar < 1024 px tampil sebagai bar melayang di bawah layar agar bar atas tetap muat. */
export function JobIndicator() {
  const a = useJobs((s) => s.active)
  const name = a ? `${a.label.charAt(0).toUpperCase()}${a.label.slice(1)}` : ''
  const label = !a ? '' : a.status === 'queued' ? `Antre #${a.position ?? '–'}` : a.cancel_requested ? 'Membatalkan…' : `${name} ${Math.round(a.seconds ?? 0)} s`
  const floating = 'max-lg:fixed max-lg:inset-x-3 max-lg:bottom-3 max-lg:z-40 max-lg:rounded-kontrol max-lg:border max-lg:border-garis max-lg:bg-white max-lg:p-2 max-lg:shadow-[0_4px_16px_rgba(0,0,0,0.15)]'
  return (
    <span aria-live="polite" className={`flex items-center gap-2 text-[13px] ${a ? floating : ''}`}>
      {a && (
        <>
          <StatusChip
            tone="proses"
            hideLabel="3xl"
            label={label}
            detail={<><b>{name}</b> {a.status === 'queued' ? `menunggu di antrean server (posisi ${a.position ?? '–'}); satu hitungan berat berjalan bergantian.` : a.cancel_requested ? 'sedang dibatalkan di server.' : `berjalan di server ${Math.round(a.seconds ?? 0)} s.`} Batal menghentikan prosesnya.</>}
          />
          <span aria-hidden="true" className="grow lg:hidden">{label}</span>
          <Button size="sm" variant="tipis" onClick={() => void cancelActive()} disabled={a.cancel_requested}>Batal</Button>
        </>
      )}
    </span>
  )
}

/** Layar 0 (mode multi): kasus milik pengguna, riwayat versi kasus terbuka, pesan simpan/buka. */
export function WorkspacePanel() {
  const listSeq = useSession((s) => s.listSeq)
  const msg = useSession((s) => s.msg)
  const busy = useSession((s) => s.busy)
  const link = useLink()
  const [rows, setRows] = useState<WsCase[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [versions, setVersions] = useState<WsVersion[]>([])
  const [confirm, setConfirm] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [shareFor, setShareFor] = useState<WsCase | null>(null)
  useEffect(() => {
    let alive = true
    wsList().then((r) => alive && setRows(r)).catch((e: unknown) => alive && setErr(e instanceof Error ? e.message : String(e)))
    return () => { alive = false }
  }, [listSeq, reload])
  const head = link?.head
  const linkId = link?.id
  useEffect(() => {
    let alive = true
    if (linkId) wsVersions(linkId).then((v) => alive && setVersions(v)).catch(() => undefined)
    return () => { alive = false }
  }, [linkId, head])
  const s = useSession.getState()
  return (
    <Section title="Ruang kerja saya" aside={<span className="font-mono text-[13px] text-abu">{rows?.length ?? 0} kasus</span>}>
      {msg && <span role="status" className={`text-[13px] ${msg.ok ? 'text-abu' : 'text-merah'}`}>{msg.text}</span>}
      {err && <span className="text-[13px] text-merah">{err}</span>}
      {rows && rows.length > 0 ? (
        <Table<WsCase>
          rowKey={(r) => r.id}
          rows={rows}
          selected={(r) => r.id === linkId}
          columns={[
            { key: 'n', head: 'Kasus', render: (r) => <span className="flex flex-wrap items-center gap-1.5">{r.name}{r.has_draft && <Badge kind="asumsi">belum disimpan</Badge>}</span> },
            { key: 's', head: 'Asal', width: 130, render: (r) => <span className="text-[13px] text-abu">{r.source.replace('contoh:', 'contoh ')}</span> },
            { key: 'v', head: 'Versi', width: 60, mono: true, render: (r) => `v${r.head_version}` },
            { key: 'b', head: 'Dibagikan', width: 90, render: (r) => <span className="text-[13px] text-abu">{r.shared_with ? `${r.shared_with} orang` : '–'}</span> },
            { key: 'u', head: 'Diubah', width: 160, render: (r) => <span className="text-[13px] text-abu">{when(r.updated_at)}</span> },
            {
              key: 'a', head: '', width: 250, render: (r) => (
                <span className="flex gap-1.5">
                  {r.id === linkId ? <span className="text-[13px] text-abu">terbuka</span> : <Button size="sm" onClick={() => void s.openWs(r.id)} disabled={busy}>Buka</Button>}
                  <Button size="sm" variant="tipis" onClick={() => setShareFor(shareFor?.id === r.id ? null : r)}>Bagikan</Button>
                  {confirm === r.id ? (
                    <Button size="sm" variant="tipis" onClick={() => { void wsDelete(r.id).then(() => { setConfirm(null); setReload((x) => x + 1) }) }}>Yakin hapus?</Button>
                  ) : (
                    <Button size="sm" variant="tipis" onClick={() => setConfirm(r.id)}>Hapus</Button>
                  )}
                </span>
              ),
            },
          ]}
        />
      ) : (
        rows && <Note>Belum ada kasus. Duplikat kasus contoh di bawah, buat lewat wizard (Kasus baru), atau import file lalu Simpan ke ruang kerja.</Note>
      )}
      {shareFor && <SharePanel c={shareFor} onChange={() => setReload((x) => x + 1)} onClose={() => setShareFor(null)} />}
      {link && versions.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span className="border-b border-hitam pb-1.5 text-sm font-semibold">Riwayat versi · {link.name}</span>
          <ol className="m-0 flex list-none flex-col p-0">
            {versions.map((v) => (
              <li key={v.number} className="flex flex-wrap items-center gap-3 border-b border-garis py-1.5 text-[13px]">
                <span className="w-10 font-mono">v{v.number}</span>
                <span className="min-w-0 grow">{v.note || <span className="text-abu">(tanpa catatan)</span>}</span>
                <span className="text-abu">{v.author} · {when(v.created_at)}</span>
                {(link.viewing ?? link.head) === v.number ? <span className="text-abu">dimuat</span> : <Button size="sm" variant="tipis" onClick={() => void s.openVersion(v.number)}>Buka</Button>}
              </li>
            ))}
          </ol>
          {link.draftAt && <span className="text-[13px]">Perubahan belum disimpan dari {when(link.draftAt)} sedang dimuat. <button type="button" onClick={() => void s.discardDraft()} className="cursor-pointer border-0 bg-transparent p-0 text-[13px] text-biru-teks underline decoration-dotted">Buang perubahan</button></span>}
          <Note>{link.role === 'viewer' ? `Dibagikan baca-saja oleh ${link.ownerName ?? 'pemilik'}: versi lama bisa dibuka untuk dilihat; perubahan tidak bisa disimpan${link.canDuplicate ? ' — duplikat untuk mengubahnya' : ''}.` : 'Buka versi lama lalu Simpan untuk menjadikannya versi terbaru (riwayat tidak ditimpa). Perubahan belum disimpan dijaga otomatis sebagai draft.'}</Note>
        </div>
      )}
    </Section>
  )
}

/** Berbagi baca-saja satu kasus: daftar penerima, tambah lewat email (+ izin duplikat), cabut. */
function SharePanel({ c, onChange, onClose }: { c: WsCase; onChange: () => void; onClose: () => void }) {
  const [shares, setShares] = useState<WsShare[]>([])
  const [email, setEmail] = useState('')
  const [dup, setDup] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    let alive = true
    wsShares(c.id).then((s) => alive && setShares(s)).catch(() => undefined)
    emailRef.current?.focus()
    return () => { alive = false }
  }, [c.id])
  const add = async () => {
    setErr(null)
    try {
      setShares(await wsShareAdd(c.id, email.trim(), dup))
      setEmail('')
      onChange()
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }
  // Setelah cabut, daftar dimuat ulang dari server (sumber kebenaran): di uji VPS (Tahap 18b) jawaban 204 lewat
  // Cloudflare Tunnel tercatat gagal di browser walau server sudah mencabut, dan panel tidak ikut segar.
  const remove = async (uid: number) => {
    setErr(null)
    let failure: string | null = null
    try {
      await wsShareRemove(c.id, uid)
    } catch (e) {
      failure = e instanceof Error ? e.message : String(e)
    }
    try {
      const fresh = await wsShares(c.id)
      setShares(fresh)
      if (failure && fresh.some((s) => s.user_id === uid)) setErr(`Gagal mencabut: ${failure}`)
    } catch (e) {
      setErr(failure ? `Gagal mencabut: ${failure}` : e instanceof Error ? e.message : String(e))
    }
    onChange()
  }
  return (
    <div className="flex flex-col gap-2 rounded-kontrol border border-garis p-4" role="region" aria-label={`Berbagi ${c.name}`}>
      <span className="flex items-center gap-2"><span className="grow text-sm font-semibold">Bagikan baca-saja · {c.name}</span><Button size="sm" variant="tipis" onClick={onClose}>Tutup</Button></span>
      <Note>Penerima melihat versi terakhir, riwayat versi, dan hasil tersimpan; tidak bisa mengubah; perubahan belum disimpan Anda tidak terlihat. Penerima harus sudah pernah masuk ke Vesper.</Note>
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); void add() }}>
        <label className="flex items-center gap-1.5 text-[13px]">Email
          <input ref={emailRef} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="h-8 w-56 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam" />
        </label>
        <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={dup} onChange={(e) => setDup(e.target.checked)} /> boleh duplikat</label>
        <button type="submit" disabled={!email.trim()} className="inline-flex h-8 cursor-pointer items-center rounded-kontrol border-0 bg-hitam px-3 text-[13px] font-medium text-white disabled:cursor-not-allowed disabled:opacity-40">Bagikan</button>
      </form>
      {err && <span role="alert" className="text-[13px] text-merah">{err}</span>}
      {shares.length > 0 ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {shares.map((s) => (
            <li key={s.user_id} className="flex flex-wrap items-center gap-3 border-t border-garis py-1.5 text-[13px]">
              <span className="min-w-0 grow">{s.name} <span className="text-abu">{s.email}</span></span>
              <span className="text-abu">{s.can_duplicate ? 'boleh duplikat' : 'tanpa duplikat'} · sejak {when(s.created_at)}</span>
              <Button size="sm" variant="tipis" onClick={() => void remove(s.user_id)}>Cabut</Button>
            </li>
          ))}
        </ul>
      ) : <span className="text-[13px] text-abu">Belum dibagikan ke siapa pun.</span>}
    </div>
  )
}

/** Layar 0 (mode multi): kasus yang dibagikan orang lain ke saya (baca-saja). */
export function SharedPanel() {
  const listSeq = useSession((s) => s.listSeq)
  const busy = useSession((s) => s.busy)
  const link = useLink()
  const [rows, setRows] = useState<WsCase[] | null>(null)
  useEffect(() => {
    let alive = true
    wsShared().then((r) => alive && setRows(r)).catch(() => alive && setRows([]))
    return () => { alive = false }
  }, [listSeq, link?.id])
  if (!rows || rows.length === 0) return null
  const s = useSession.getState()
  return (
    <Section title="Dibagikan ke saya" aside={<span className="font-mono text-[13px] text-abu">{rows.length} kasus · baca saja</span>}>
      <Table<WsCase>
        rowKey={(r) => r.id}
        rows={rows}
        selected={(r) => r.id === link?.id}
        columns={[
          { key: 'n', head: 'Kasus', render: (r) => r.name },
          { key: 'o', head: 'Pemilik', width: 140, render: (r) => r.owner_name },
          { key: 'v', head: 'Versi', width: 60, mono: true, render: (r) => `v${r.head_version}` },
          { key: 'u', head: 'Diubah', width: 160, render: (r) => <span className="text-[13px] text-abu">{when(r.updated_at)}</span> },
          {
            key: 'a', head: '', width: 180, render: (r) => (
              <span className="flex gap-1.5">
                {r.id === link?.id ? <span className="text-[13px] text-abu">terbuka</span> : <Button size="sm" onClick={() => void s.openWs(r.id)} disabled={busy}>Buka</Button>}
                {r.can_duplicate && <Button size="sm" variant="tipis" disabled={busy} onClick={() => void wsDuplicate(r.id).then((x) => s.openWs(x.id))}>Duplikat</Button>}
              </span>
            ),
          },
        ]}
      />
    </Section>
  )
}
