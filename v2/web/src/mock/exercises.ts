// Tahap 15: soal latihan kasus contoh dibundel (cases/<id>.soal.json) agar tampil tanpa API; kunci tetap dari API.
import type { Exercise } from '../api/case'
import k15Soal from '../../../cases/k15-batam.soal.json'

export const EXERCISES: Record<string, Exercise> = {
  'k15-batam': k15Soal as unknown as Exercise,
}
