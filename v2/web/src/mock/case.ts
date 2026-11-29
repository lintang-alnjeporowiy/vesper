// Tahap 2–3: kasus dibaca langsung dari file JSON (belum ada API). Lihat SPEC §9.1.
import type { Case } from '../api/case'
import k15Json from '../../../cases/k15-batam.json'
import k21Json from '../../../cases/k21-gresik.json'
import k24Json from '../../../cases/k24-palu.json'

export const K15: Case = k15Json as unknown as Case
/** Tahap 12b: K21 diekstrak lewat template standar (tools/extract_k21.py). */
export const K21: Case = k21Json as unknown as Case
/** Tahap 12c: K24 diekstrak lewat template standar (tools/extract_k24.py). */
export const K24: Case = k24Json as unknown as Case

export interface CaseListItem {
  id: string
  name: string
  location: string
  status: 'siap' | 'belum diekstrak'
  data?: Case
}

export const CASES: CaseListItem[] = [
  { id: 'k15-batam', name: 'K15 · KI Batam', location: 'Batam, Kep. Riau', status: 'siap', data: K15 },
  { id: 'k21-gresik', name: 'K21 · KEK Gresik', location: 'Gresik, Jawa Timur', status: 'siap', data: K21 },
  { id: 'k24-palu', name: 'K24 · KEK Palu', location: 'Palu, Sulawesi Tengah', status: 'siap', data: K24 },
]
