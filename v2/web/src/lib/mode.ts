// Tahap 17b: mode aplikasi & label versi kasus untuk job — modul kecil tanpa impor store (menghindari impor melingkar).
export type AppMode = 'local' | 'multi'
export interface CaseRef { case_id: string; case_version: number }

let mode: AppMode = 'local'
let caseRef: () => CaseRef | null = () => null

export const getMode = () => mode
export const setMode = (m: AppMode) => { mode = m }
/** kasus ruang kerja & versi yang sedang dihitung (null bila ada perubahan belum disimpan / tidak tertaut) */
export const currentCaseRef = () => caseRef()
export const setCaseRefProvider = (f: () => CaseRef | null) => { caseRef = f }
