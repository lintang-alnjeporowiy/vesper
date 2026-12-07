# Vesper (v2)

Kode **Vesper**: restart proyek modernisasi model TPT (Perencanaan Transportasi Laut) dengan pendekatan **UI-first**: engine Python teraudit + UI web, hasil yang belum dihitung engine berlabel `placeholder`.

## Menjalankan di Windows

Satu perintah, satu port: FastAPI menyajikan API (`/api`) dan UI web (`/`) di **http://127.0.0.1:8000**.

### 1. Pasang prasyarat (sekali saja)
| Alat | Untuk | Cara pasang (PowerShell) |
|---|---|---|
| **uv** | Python 3.13 + paket engine (uv mengunduh Python sendiri; Python Windows Store tidak dipakai) | `winget install --id=astral-sh.uv -e` atau `powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **Node.js LTS** (≥ 20) | membangun UI web (hanya saat build pertama / setelah kode web berubah) | `winget install OpenJS.NodeJS.LTS` atau unduh di nodejs.org |
| **Git** (opsional) | mengambil kode | `winget install Git.Git` |

Tutup lalu buka lagi terminal setelah memasang, agar `uv` dan `npm` terbaca di PATH (`uv --version`, `npm --version`).

### 2. Ambil kode
`git clone <alamat repo> TPT` atau ekstrak arsip ZIP repo ke satu folder (mis. `D:\TPT`). Bahan Excel kelompok (`referensi/`) **tidak** ikut dan tidak dibutuhkan untuk menjalankan.

### 3. Jalankan
- **Klik dua kali `Vesper.cmd`** di folder `v2`, atau dari terminal (folder repo):
  ```powershell
  powershell -File v2\tools\run.ps1
  ```
- Pertama kali skrip memasang paket engine (`uv sync`) dan web (`npm ci`), lalu membangun web — sekitar 1–3 menit tergantung internet. Berikutnya langsung jalan (build diulang otomatis hanya bila kode web atau berkas kasus berubah).
- Browser terbuka sendiri ke http://127.0.0.1:8000. Dokumentasi API: http://127.0.0.1:8000/docs. **Ctrl+C** (atau tutup jendela) untuk berhenti.

| Opsi | Arti |
|---|---|
| `-Port 8080` | port lain (bila 8000 sudah dipakai) |
| `-Rebuild` | paksa build ulang web |
| `-NoBrowser` | jangan buka browser |
| `-Lan` | bisa dibuka perangkat lain di jaringan yang sama (alamat jaringan dicetak; izinkan di Windows Firewall bila diminta) |

Contoh lewat peluncur: `Vesper.cmd -Port 8080`.

### Masalah umum
| Gejala | Penyebab & solusi |
|---|---|
| `'uv' tidak ditemukan` / `'npm' tidak ditemukan` | prasyarat belum dipasang atau terminal belum dibuka ulang (langkah 1) |
| `Port 8000 sudah dipakai` | Vesper lain / dev server masih jalan → tutup, atau `-Port 8080` |
| "running scripts is disabled" | jalankan lewat `Vesper.cmd` (memakai `-ExecutionPolicy Bypass` hanya untuk skrip ini) |
| Halaman "build web belum ada" | build gagal / belum dijalankan → `Vesper.cmd -Rebuild` dan baca pesan galatnya |

Data kasus = berkas JSON di `v2/cases/`; kasus baru masuk lewat **Import file** di layar 0 (template Excel versi 2 — isi 4 sheet inti, data kurang ditanyakan di dialog — atau JSON) dan disimpan lewat **Export JSON**. Mode bawaan ini (satu pengguna) tidak memakai database dan tidak mengirim data keluar mesin.

### Mode multi-user (server, Tahap 17)
Satu kode, dua mode: tanpa pengaturan apa pun Vesper berjalan sebagai **mode lokal** (di atas). Mode multi-user diaktifkan lewat variabel lingkungan sebelum menjalankan server:

| Variabel | Isi |
|---|---|
| `VESPER_MODE=multi` | aktifkan akun, sesi, ruang kerja (wajib login) |
| `VESPER_DB` | berkas SQLite di luar repo (bawaan `~/.vesper/vesper.db`) — cadangkan berkas ini |
| `VESPER_SECRET` | kunci acak panjang untuk hash kode masuk (wajib di server; tanpa ini kode lama tidak berlaku setelah restart) |
| `VESPER_ADMIN_EMAILS` | email admin dipisah koma (selalu boleh daftar, berperan admin) |
| `VESPER_MAX_USERS` | batas jumlah akun (bawaan 50); pendaftaran terbuka sampai batas ini |
| `VESPER_SMTP_HOST`, `VESPER_SMTP_PORT`, `VESPER_SMTP_USER`, `VESPER_SMTP_PASSWORD`, `VESPER_SMTP_FROM`, `VESPER_SMTP_TLS` (`starttls`/`ssl`/`none`) | pengiriman kode masuk lewat email; tanpa `VESPER_SMTP_HOST` kode hanya dicatat di log server (`VESPER_MAIL_BACKEND=console`, untuk uji) |
| `VESPER_COOKIE_SECURE=1` | cookie sesi hanya lewat HTTPS (wajib di server publik) |
| `VESPER_SESSION_DAYS` | lama sesi (bawaan 14 hari) |
| `VESPER_TRUST_PROXY=1` | ambil IP klien dari `X-Forwarded-For` (hanya di belakang reverse proxy, mis. Caddy) — dipakai batas laju & log aktivitas |

Pemilik kasus bisa **membagikan baca-saja** ke email pengguna terdaftar (layar 0 → Bagikan; izin duplikat; Cabut). Setiap pengguna bisa **mengekspor** semua datanya (menu nama → Ekspor data saya) dan **menghapus akunnya**. Admin melihat pengguna & **log aktivitas** (90 hari) di layar 0. Batas: 240 permintaan/menit per IP (20/menit untuk kode masuk), upload import 5 MB.

Di mode multi, optimasi, Solve wizard, skenario, sensitivitas, dan kunci soal Bagian B dijalankan lewat **antrean** (satu proses pekerja; 1 hitungan aktif per pengguna, maks 20 antre; batas waktu MILP ≤ 120 s; Batal menghentikan proses di server); hasil dengan isi sama dipakai ulang. Memori puncak satu hitungan ±170 MB (optimasi K15).

Pengguna masuk dengan email → kode 6 digit (berlaku 10 menit, maks 5 percobaan, maks 3 permintaan per 15 menit) — tanpa sandi; email baru otomatis dibuatkan akun. Admin: `GET/PATCH /api/admin/users` (nonaktifkan akun, ubah peran). Rahasia disimpan di berkas env di luar repo, bukan di kode.

## Mengembangkan
| Perintah (dari folder repo) | Isi |
|---|---|
| `powershell -File v2\tools\dev.ps1` | API (uvicorn `--reload`) + web Vite (hot reload) di :5173 |
| `powershell -File v2\tools\check.ps1 [-Install]` | ruff, pytest, tsc, oxlint, vite build (+ instalasi bersih) |

## Isi folder
| File | Isi |
|---|---|
| [docs/01_SPEC.md](docs/01_SPEC.md) | sumber kebenaran: domain, kontrak data, rantai kalkulasi, optimasi, peta layar, arsitektur, temuan audit Excel (K15, K21, K24), keputusan |
| [docs/02_ROADMAP.md](docs/02_ROADMAP.md) | tahapan, rekomendasi effort, dan **Progres** |
| [blueprint/index.html](blueprint/index.html) | peta variabel interaktif, peta layar, prototipe rantai hitung 1 rute (statis) |
| [cases/](cases/) | kasus K15 (Batam), K21 (Gresik), K24 (Palu) + `case.schema.json` |
| [engine/](engine/README.md) | engine Python (uv): model `Case`, kalkulasi, optimizer HiGHS, template Excel, FastAPI (`src/tpt_api`) |
| [web/](web/src/App.tsx) | UI React + Vite + Tailwind + Zustand, layar 0–12 |
| [design/](design/wireframe-2a.fig) | wireframe OpenPencil (Tahap 2a) + pratinjau PNG |
| [tools/](tools/) | `run.ps1`, `dev.ps1`, `check.ps1`, ekstraksi K15/K21/K24, export skema & OpenAPI |

`../apps/` = v1 (referensi saja, tidak dilanjutkan). Bahan asli TPT ada di `../referensi/` (tidak masuk git).
