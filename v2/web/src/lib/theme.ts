// Tahap 13b: tema terang / gelap / ikut sistem (SPEC §8). Pilihan disimpan di browser; nilai efektif dipasang
// sebagai <html data-theme="dark"> — token warna di index.css ditukar di sana. Skrip awal di index.html memakai kunci sama.
import { useSyncExternalStore } from 'react'

export type ThemePref = 'sistem' | 'terang' | 'gelap'
const KEY = 'tpt-planner.theme'
const media = typeof window !== 'undefined' ? window.matchMedia('(prefers-color-scheme: dark)') : null
const listeners = new Set<() => void>()

function read(): ThemePref {
  try {
    const v = window.localStorage.getItem(KEY)
    return v === 'terang' || v === 'gelap' ? v : 'sistem'
  } catch {
    return 'sistem'
  }
}

let pref: ThemePref = typeof window !== 'undefined' ? read() : 'sistem'

export const isDark = (p: ThemePref = pref) => p === 'gelap' || (p === 'sistem' && !!media?.matches)

function apply() {
  const root = document.documentElement
  if (isDark()) root.dataset.theme = 'dark'
  else delete root.dataset.theme
  listeners.forEach((l) => l())
}

export function setThemePref(p: ThemePref) {
  pref = p
  try {
    window.localStorage.setItem(KEY, p)
  } catch {
    /* penyimpanan browser diblokir */
  }
  apply()
}

media?.addEventListener('change', () => pref === 'sistem' && apply())

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

/** [pilihan, gelap efektif] — dipakai sakelar di tab Pengaturan. */
export function useTheme(): [ThemePref, boolean] {
  const p = useSyncExternalStore(subscribe, () => pref)
  const dark = useSyncExternalStore(subscribe, () => isDark())
  return [p, dark]
}
