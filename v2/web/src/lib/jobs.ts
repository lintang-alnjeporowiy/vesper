// Tahap 17b: hitung berat lewat antrean di mode multi (proses pekerja di server, batal nyata); mode lokal = sinkron.
import { create } from 'zustand'
import type { JobOut } from '../api/case'
import { type JobKind, jobCancel, jobGet, jobResult, jobSubmit } from '../api/client'
import { currentCaseRef, getMode } from './mode'

interface JobsState {
  active: (JobOut & { label: string }) | null
  set: (j: (JobOut & { label: string }) | null) => void
}

export const useJobs = create<JobsState>((set) => ({ active: null, set: (active) => set({ active }) }))

export const JOB_LABEL: Record<JobKind, string> = {
  optimize: 'optimasi', solve: 'Solve wizard', scenarios: 'skenario', sensitivity: 'sensitivitas', exercise_key: 'kunci soal',
}

const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms))

/** Batalkan job aktif (tombol di bar atas); proses pekerja di server dihentikan. */
export async function cancelActive() {
  const a = useJobs.getState().active
  if (a) await jobCancel(a.id).catch(() => undefined)
}

/**
 * Jalankan hitung berat: mode lokal → `sync()` (endpoint sinkron); mode multi → kirim job, pantau tiap 1 s (status &
 * posisi antrean di `useJobs`), ambil hasil. `signal` dibatalkan → job dibatalkan di server. Hasil dengan isi sama
 * diambil langsung dari hitungan sebelumnya.
 */
export async function runHeavy<T>(kind: JobKind, payload: unknown, sync: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  if (getMode() !== 'multi') return sync()
  const ref = currentCaseRef()
  let job = await jobSubmit(kind, payload, ref?.case_id, ref?.case_version)
  const label = JOB_LABEL[kind]
  const onAbort = () => void jobCancel(job.id).catch(() => undefined)
  signal?.addEventListener('abort', onAbort)
  try {
    while (job.status === 'queued' || job.status === 'running') {
      useJobs.getState().set({ ...job, label })
      await sleep(1000)
      job = await jobGet(job.id)
    }
    if (job.status === 'cancelled') throw new DOMException('dibatalkan', 'AbortError')
    if (job.status === 'failed') throw new Error(job.error ?? 'hitungan gagal')
    return (await jobResult(job.id)).data as T
  } finally {
    signal?.removeEventListener('abort', onAbort)
    if (useJobs.getState().active?.id === job.id) useJobs.getState().set(null)
  }
}
