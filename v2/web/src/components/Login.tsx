// Tahap 17a: layar masuk/daftar mode multi — kode akses dikirim ke email (tanpa sandi).
import { useEffect, useRef, useState } from 'react'
import { authRequestCode, authVerify } from '../api/client'
import vesperLogo from '../assets/vesper.svg'
import { useSession } from '../lib/session'
import { Note } from './ui'

const input = 'h-10 w-full rounded-kontrol border border-garis bg-white px-3 text-base text-hitam'
const primary = 'inline-flex h-10 w-full cursor-pointer items-center justify-center rounded-kontrol border-0 bg-hitam px-4 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40'

export function Login() {
  const setMe = useSession((s) => s.setMe)
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [step, setStep] = useState<'email' | 'code'>('email')
  const [info, setInfo] = useState<{ minutes: number; newAccount: boolean } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const codeRef = useRef<HTMLInputElement>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  useEffect(() => (step === 'code' ? codeRef : emailRef).current?.focus(), [step])

  const request = async () => {
    setBusy(true)
    setErr(null)
    try {
      const r = await authRequestCode(email.trim())
      setInfo({ minutes: r.minutes, newAccount: r.new_account })
      setStep('code')
      setCode('')
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  const verify = async () => {
    setBusy(true)
    setErr(null)
    try {
      setMe(await authVerify(email.trim(), code.trim(), name.trim()))
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-permukaan p-4">
      <div className="flex w-full max-w-[400px] flex-col gap-5 rounded-kontrol border border-garis bg-white p-6 md:p-8">
        <img src={vesperLogo} alt="Vesper" className="h-7 w-auto self-start dark:invert" />
        <div className="flex flex-col gap-1">
          <h1 className="m-0 text-2xl font-normal">{step === 'email' ? 'Masuk atau daftar' : 'Masukkan kode'}</h1>
          <Note>{step === 'email' ? 'Kami mengirim kode akses 6 digit ke email Anda — tanpa sandi. Email baru otomatis dibuatkan akun.' : `Kode dikirim ke ${email.trim()} dan berlaku ${info?.minutes ?? 10} menit.`}</Note>
        </div>
        {step === 'email' ? (
          <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void request() }}>
            <label className="flex flex-col gap-1.5 text-sm">
              Email
              <input ref={emailRef} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} className={input} />
            </label>
            <button type="submit" disabled={busy || !email.trim()} className={primary}>{busy ? 'Mengirim…' : 'Kirim kode'}</button>
          </form>
        ) : (
          <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void verify() }}>
            <label className="flex flex-col gap-1.5 text-sm">
              Kode akses
              <input ref={codeRef} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]*" maxLength={7} required value={code} onChange={(e) => setCode(e.target.value)} className={`${input} font-mono tracking-[0.3em]`} />
            </label>
            {info?.newAccount && (
              <label className="flex flex-col gap-1.5 text-sm">
                Nama tampilan <span className="text-[13px] text-abu">(akun baru; boleh dikosongkan)</span>
                <input autoComplete="name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={input} />
              </label>
            )}
            <button type="submit" disabled={busy || code.replace(/\D/g, '').length !== 6} className={primary}>{busy ? 'Memeriksa…' : info?.newAccount ? 'Buat akun & masuk' : 'Masuk'}</button>
            <span className="flex flex-wrap gap-4 text-[13px]">
              <button type="button" onClick={() => void request()} disabled={busy} className="cursor-pointer border-0 bg-transparent p-0 text-biru-teks underline decoration-dotted">Kirim ulang kode</button>
              <button type="button" onClick={() => { setStep('email'); setErr(null) }} className="cursor-pointer border-0 bg-transparent p-0 text-biru-teks underline decoration-dotted">Ganti email</button>
            </span>
          </form>
        )}
        {err && <span role="alert" className="text-[13px] text-merah">{err}</span>}
      </div>
    </main>
  )
}
