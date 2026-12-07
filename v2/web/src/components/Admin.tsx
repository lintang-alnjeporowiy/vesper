// Tahap 17c: panel admin (mode multi) — daftar pengguna (aktif/nonaktif, peran) & log aktivitas 90 hari.
import { useEffect, useState } from 'react'
import type { AuditRow, UserRow } from '../api/case'
import { adminAudit, adminPatchUser, adminUsers } from '../api/client'
import { useSession } from '../lib/session'
import { Badge, Button, Note, Section, Table } from './ui'

const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' }) : '–')
const ACTIONS = ['', 'daftar', 'masuk', 'keluar', 'kasus.buat', 'kasus.hapus', 'versi.simpan', 'berbagi.tambah', 'berbagi.cabut', 'job.kirim', 'job.batal', 'admin.ubah_pengguna', 'data.ekspor', 'akun.hapus']

export function AdminPanel() {
  const me = useSession((s) => s.me)
  const [users, setUsers] = useState<UserRow[]>([])
  const [log, setLog] = useState<AuditRow[]>([])
  const [action, setAction] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  useEffect(() => {
    let alive = true
    adminUsers().then((u) => alive && setUsers(u)).catch((e: unknown) => alive && setErr(String(e)))
    adminAudit(action || undefined).then((l) => alive && setLog(l)).catch(() => undefined)
    return () => { alive = false }
  }, [action, reload])
  const patch = async (id: number, p: Parameters<typeof adminPatchUser>[1]) => {
    try {
      await adminPatchUser(id, p)
      setReload((x) => x + 1)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }
  if (me?.role !== 'admin') return null
  return (
    <Section title="Admin" aside={<Badge kind="audit">{users.length} pengguna</Badge>}>
      {err && <span role="alert" className="text-[13px] text-merah">{err}</span>}
      <Table<UserRow>
        rowKey={(u) => String(u.id)}
        rows={users}
        columns={[
          { key: 'e', head: 'Pengguna', render: (u) => <span className="flex flex-col"><span>{u.name}</span><span className="text-[13px] text-abu">{u.email}</span></span> },
          { key: 'r', head: 'Peran', width: 80, render: (u) => u.role },
          { key: 's', head: 'Status', width: 90, render: (u) => (u.status === 'active' ? <Badge kind="input">aktif</Badge> : <Badge kind="gugur">nonaktif</Badge>) },
          { key: 'c', head: 'Kasus', width: 60, mono: true, render: (u) => String(u.cases) },
          { key: 'l', head: 'Terakhir masuk', width: 140, render: (u) => <span className="text-[13px] text-abu">{when(u.last_login)}</span> },
          {
            key: 'a', head: '', width: 220, render: (u) => u.id === me.id ? <span className="text-[13px] text-abu">Anda</span> : (
              <span className="flex gap-1.5">
                <Button size="sm" variant="tipis" onClick={() => void patch(u.id, { status: u.status === 'active' ? 'disabled' : 'active' })}>{u.status === 'active' ? 'Nonaktifkan' : 'Aktifkan'}</Button>
                <Button size="sm" variant="tipis" onClick={() => void patch(u.id, { role: u.role === 'admin' ? 'user' : 'admin' })}>{u.role === 'admin' ? 'Jadikan user' : 'Jadikan admin'}</Button>
              </span>
            ),
          },
        ]}
      />
      <div className="flex flex-col gap-1.5">
        <span className="flex flex-wrap items-center gap-2 border-b border-hitam pb-1.5">
          <span className="grow text-sm font-semibold">Log aktivitas (90 hari, 200 terakhir)</span>
          <label className="flex items-center gap-1.5 text-[13px]">aksi
            <select value={action} onChange={(e) => setAction(e.target.value)} className="h-8 rounded-kontrol border border-garis bg-white px-2 text-[13px] text-hitam">
              {ACTIONS.map((a) => <option key={a} value={a}>{a || 'semua'}</option>)}
            </select>
          </label>
        </span>
        <div className="max-h-80 overflow-y-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead><tr className="text-left text-abu"><th className="py-1 pr-2 font-medium">Waktu</th><th className="py-1 pr-2 font-medium">Pengguna</th><th className="py-1 pr-2 font-medium">Aksi</th><th className="py-1 pr-2 font-medium">Detail</th><th className="py-1 font-medium">IP</th></tr></thead>
            <tbody>
              {log.map((r) => (
                <tr key={r.id} className="border-t border-garis">
                  <td className="py-1 pr-2 whitespace-nowrap">{when(r.at)}</td>
                  <td className="py-1 pr-2">{r.email}</td>
                  <td className="py-1 pr-2 font-mono">{r.action}</td>
                  <td className="py-1 pr-2 text-abu">{[r.target, r.detail].filter(Boolean).join(' · ')}</td>
                  <td className="py-1 font-mono text-abu">{r.ip}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Note>Admin ditentukan lewat env VESPER_ADMIN_EMAILS (selalu admin saat masuk). Menonaktifkan akun langsung mencabut semua sesinya.</Note>
      </div>
    </Section>
  )
}
