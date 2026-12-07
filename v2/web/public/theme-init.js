// Tahap 13b: tema dipasang sebelum render (tanpa kedip); sama dengan lib/theme.ts.
// Tahap 17c: berkas terpisah (bukan skrip inline) agar lolos Content-Security-Policy script-src 'self'.
try {
  var t = localStorage.getItem('tpt-planner.theme') || 'sistem'
  if (t === 'gelap' || (t === 'sistem' && matchMedia('(prefers-color-scheme: dark)').matches))
    document.documentElement.dataset.theme = 'dark'
} catch {
  /* localStorage tidak tersedia */
}
