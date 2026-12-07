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
| `VESPER_PORT` | port lokal uvicorn di server (bawaan 6969; hanya 127.0.0.1) |
| `VESPER_CLIENT_IP_HEADER=cf-connecting-ip` | IP pengguna dari header Cloudflare (hanya untuk koneksi dari cloudflared lokal) — batas laju & log aktivitas |
| `VESPER_DOCS=0` | matikan `/docs`, `/redoc`, `/openapi.json` di server publik |
| `VESPER_TRUST_PROXY=1` | ambil IP klien dari `X-Forwarded-For` (hanya di belakang reverse proxy, mis. Caddy) — dipakai batas laju & log aktivitas |

Pemilik kasus bisa **membagikan baca-saja** ke email pengguna terdaftar (layar 0 → Bagikan; izin duplikat; Cabut). Setiap pengguna bisa **mengekspor** semua datanya (menu nama → Ekspor data saya) dan **menghapus akunnya**. Admin melihat pengguna & **log aktivitas** (90 hari) di layar 0. Batas: 240 permintaan/menit per sesi masuk (belum masuk: per IP) dengan plafon 1200/menit per IP — satu kelas di balik satu Wi-Fi/NAT tidak berbagi satu jatah; kode masuk 20/menit per IP (kelas besar masuk bertahap ±2 menit); upload import 5 MB.

Di mode multi, optimasi, Solve wizard, skenario, sensitivitas, dan kunci soal Bagian B dijalankan lewat **antrean** (satu proses pekerja; 1 hitungan aktif per pengguna, maks 20 antre; batas waktu MILP ≤ 120 s; Batal menghentikan proses di server); hasil dengan isi sama dipakai ulang. Memori puncak satu hitungan ±190 MB (optimasi/Solve K15 di Linux; Windows ±170 MB).

Pengguna masuk dengan email → kode 6 digit (berlaku 10 menit, maks 5 percobaan, maks 3 permintaan per 15 menit) — tanpa sandi; email baru otomatis dibuatkan akun. Admin: `GET/PATCH /api/admin/users` (nonaktifkan akun, ubah peran). Email di `VESPER_ADMIN_EMAILS` dijadikan admin **saat masuk** (setelah mengubah daftar: keluar lalu masuk lagi); menghapus email dari daftar tidak menurunkan peran — turunkan lewat panel Admin. Rahasia disimpan di berkas env di luar repo, bukan di kode.

## Deploy ke VPS (Tahap 18)
Target: Ubuntu 24.04 LTS, 1 vCPU, RAM ±1 GB, mode multi-user. Akses publik lewat **Cloudflare Tunnel** (dikelola dari dashboard): hostname Vesper → `http://localhost:6969`; HTTPS & sertifikat di Cloudflare, tanpa Nginx/certbot dan tanpa port masuk 80/443. Build web dilakukan **di mesin dev**, bukan di VPS. Berkas: [deploy/](deploy/) (systemd, contoh env, skrip server) dan `tools/release.ps1`, `tools/fetch-backup.ps1`; arsip rilis membawa README ini.

Susunan di server: rilis di `/opt/vesper/releases/<versi>` (masing-masing dengan `engine/.venv` sendiri; Python 3.13 dipasang uv di `/opt/vesper/python`), `/opt/vesper/current` → rilis aktif, database & cadangan di `/var/lib/vesper` (hanya user `vesper`), konfigurasi & rahasia di `/etc/vesper.env` (root:vesper, 640). Layanan `vesper` (uvicorn 1 worker, hanya `127.0.0.1:6969`, `MemoryMax=850M`) dan `vesper-backup.timer` (harian 02.30 **waktu server** — VPS Ubuntu biasanya UTC = 09.30 WIB; 14 generasi).

**0. Prasyarat:** akses SSH dengan sudo; cloudflared sudah berjalan di VPS sebagai tunnel yang dikelola dashboard; hostname (sub)domain untuk Vesper; akun SMTP untuk kode masuk. Disarankan swap total ±2 GB (bila sudah ada partisi swap, tambah swapfile secukupnya):
```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

**1. Buat rilis (di mesin dev):**
```powershell
powershell -File v2\tools\release.ps1
```
Hasil `v2\release\vesper-<versi>.tar.gz` (±1 MB; `-SkipCheck` melewati check.ps1). Salin ke VPS, mis. `scp vesper-<versi>.tar.gz <server>:/tmp/`.

**2. Pasang pertama kali (di server):**
```bash
cd /tmp && tar -xzf vesper-<versi>.tar.gz
sudo bash vesper-<versi>/deploy/install.sh /tmp/vesper-<versi>.tar.gz --admin-user "$USER" [--with-ufw]
```
Skrip memasang paket dasar, user `vesper`, uv + Python 3.13, `/etc/vesper.env` (dengan `VESPER_SECRET` acak, `VESPER_PORT=6969`, `VESPER_CLIENT_IP_HEADER=cf-connecting-ip`), unit systemd, firewall opsional (`--with-ufw`: tolak semua masuk kecuali OpenSSH — tunnel keluar dari VPS), lalu rilis pertama + cek kesehatan. Port 6969 dipakai proses lain → berhenti dengan pesan. Aman dijalankan ulang.

Bila `sudo` meminta sandi, jalankan dari sesi interaktif (`ssh -t <server>`), dan jalankan skrip dari folder yang bisa dibaca user `vesper` (mis. `cd /tmp`; home 750 membuat `sudo -u vesper …` gagal membaca cwd).

**3. Isi konfigurasi langsung di server** (jangan ditempel ke chat/repo): `sudo nano /etc/vesper.env` → `VESPER_ADMIN_EMAILS`, `VESPER_SMTP_*` (lihat penjelasan di berkasnya), lalu `sudo systemctl restart vesper`.

**4. Cloudflare Tunnel (dashboard):** Zero Trust → Networks → Tunnels → tunnel VPS ini → *Public Hostname* → *Add*: (sub)domain Vesper, Service **HTTP** (bukan HTTPS — Vesper melayani HTTP polos di 127.0.0.1; HTTPS → 502 dan log "Invalid HTTP request received"), URL **`localhost:6969`**. Di pengaturan domain Cloudflare: *Always Use HTTPS* hidup; **matikan Rocket Loader dan Email Address Obfuscation** (keduanya menyisipkan skrip yang diblokir Content-Security-Policy Vesper), juga *Web Analytics → automatic setup* untuk hostname ini (beacon-nya diblokir CSP; hanya galat konsol). Cloudflare tidak menyimpan cache JSON `/api`; aset web berhash aman di-cache.

**5. Uji asap & admin pertama:** `sudo bash /opt/vesper/current/deploy/smoke.sh` (test antrean forkserver, multi-user, berbagi + ukur memori; DB sementara), lalu buka `https://<hostname>` dan masuk dengan email admin. Cek IP asli tercatat di panel Admin → log aktivitas (bukan 127.0.0.1).

**Pembaruan & rollback:**
```bash
sudo bash /opt/vesper/current/deploy/update.sh /tmp/vesper-<versi-baru>.tar.gz   # cadangan pra-update, ganti, cek; gagal → kembali otomatis
sudo bash /opt/vesper/current/deploy/rollback.sh [versi]                          # kembali ke rilis sebelumnya (3 rilis disimpan)
```
Rollback tidak mengubah database; bila rilis baru sudah menaikkan versi skema, pulihkan cadangan `pra-update`. `rollback.sh` butuh ≥ 2 rilis terpasang (setelah pemasangan pertama ia memang menolak). `update.sh … --force` hanya untuk memasang ulang rilis yang **tidak aktif**; rilis aktif ditolak (skrip berjalan dari folder itu).

**Cadangan & pemulihan:** otomatis harian (`systemctl list-timers vesper-backup.timer`); manual `sudo -u vesper bash /opt/vesper/current/deploy/backup.sh manual`; unduh ke mesin dev `powershell -File v2\tools\fetch-backup.ps1 -Server <server>` (butuh `--admin-user` saat pasang); pulihkan `sudo bash /opt/vesper/current/deploy/restore.sh /var/lib/vesper/backup/<berkas>.db.gz` (database sekarang dicadangkan dulu sebagai `pra-pulih`).

**Kesehatan & log:** `curl -s http://127.0.0.1:6969/api/health` (harus `"mode":"multi"`), `systemctl status vesper`, `journalctl -u vesper -f` (galat, dan kode masuk bila SMTP belum diisi), `systemctl is-active cloudflared` (**jangan** `systemctl status cloudflared` saat berbagi layar/log: baris prosesnya memuat token tunnel), `systemctl show vesper -p MemoryPeak -p NRestarts`, `cat /sys/fs/cgroup/system.slice/vesper.service/memory.events` (`oom_kill` harus 0). Log akses uvicorn mencatat semua permintaan dari `127.0.0.1` (cloudflared); IP asli ada di log aktivitas (panel Admin).

| Gejala | Penyebab & solusi |
|---|---|
| 502 dari Cloudflare, log Vesper "Invalid HTTP request received" | Public Hostname bertipe HTTPS → ganti ke **HTTP**, URL `localhost:6969` |
| 502, log Vesper sepi | layanan mati → `sudo systemctl restart vesper`, baca `journalctl -u vesper` |
| Kode masuk tidak sampai | `sudo journalctl -u vesper \| grep -i "gagal mengirim"`; cek `VESPER_SMTP_*` (587 + `starttls` atau 465 + `ssl`) |
| Email admin baru belum jadi admin | peran dihitung saat masuk → keluar lalu masuk lagi |
| Banyak 429 | per sesi 240/menit, per IP 1200/menit, kode masuk 20/menit per IP — tunggu `Retry-After` |

**Uji pemulihan tanpa menyentuh produksi:** ekstrak cadangan terbaru ke folder sementara milik `vesper`, cek `PRAGMA integrity_check`, lalu jalankan salinan sebagai Vesper kedua di port lain (mis. `sudo systemd-run --unit vesper-pulih-uji -p User=vesper -p EnvironmentFile=/etc/vesper.env -E VESPER_DB=<salinan> -p WorkingDirectory=/opt/vesper/current /opt/vesper/current/engine/.venv/bin/uvicorn tpt_api.app:app --host 127.0.0.1 --port 6970 --no-proxy-headers`), cek `/api/health`, hentikan, hapus folder. Anggota grup `vesper` (user `--admin-user`) bisa membaca cadangan **dan** `/etc/vesper.env` — sengaja (cadangan sudah memuat seluruh data; user itu juga punya sudo); jangan tambahkan orang lain ke grup ini.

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
| [web/](web/src/App.tsx) | UI React + Vite + Tailwind + Zustand, layar 0–13 |
| [design/](design/wireframe-2a.fig) | wireframe OpenPencil (Tahap 2a) + pratinjau PNG |
| [tools/](tools/) | `run.ps1`, `dev.ps1`, `check.ps1`, `release.ps1` & `fetch-backup.ps1` (deploy), ekstraksi K15/K21/K24, export skema & OpenAPI |
| [deploy/](deploy/) | deploy VPS (Tahap 18, Cloudflare Tunnel): unit systemd, `vesper.env.example`, skrip `install`/`update`/`rollback`/`backup`/`restore`/`smoke` |

`../apps/` = v1 (referensi saja, tidak dilanjutkan). Bahan asli TPT ada di `../referensi/` (tidak masuk git).
