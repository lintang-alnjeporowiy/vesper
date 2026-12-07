# Vesper (TPT Planner v2) — Spesifikasi Gambaran Besar

> Status: **DRAF 2** (2026-11-21) — hasil studi file TPT (laporan, PPT, 4 workbook Excel) dan review `apps/` (v1). Semua pertanyaan terbuka & temuan audit sudah diputuskan (§11, §13).
> Dokumen ini adalah *satu-satunya* sumber kebenaran v2. Sengaja dibuat ringkas: kalau ada yang kurang, tambahkan di sini, jangan bikin dokumen baru.
> Pendamping: [02_ROADMAP.md](02_ROADMAP.md) (tahapan + rekomendasi effort) dan [../blueprint/index.html](../blueprint/index.html) (peta variabel + peta layar interaktif).

---

## 1. Apa yang dibangun

**Nama: Vesper** (2026-11-27, keputusan pengguna; terinspirasi Vesper Lynd, akuntan Treasury di *Casino Royale* yang mengawasi setiap rupiah taruhan). Logo wordmark di `logo/` (Bodoni Moda SemiBold Italic); di UI dipakai versi datar tanpa bayangan `web/src/assets/vesper.svg` (sesuai gaya §8), favicon huruf V `web/public/favicon.svg`. Nama kode internal tetap (`tpt_engine`, `tpt_api`, `TPT Planner v2` di riwayat).

**Aplikasi perencanaan transportasi laut untuk Kawasan Ekonomi/Industri (KEK/KI):** dari data soal (tenant, muatan, pelabuhan asal/tujuan, kandidat kapal, alat bongkar muat, kondisi perairan) aplikasi menghitung — dan bisa mengoptimasi — **armada kapal per rute** dan **kebutuhan terminal khusus (TERSUS/TUKS) di KEK** selama periode tinjauan (default 20 tahun), dengan biaya yang bisa dilacak sampai ke rumus dan input asalnya.

Satu kalimat produk:

> *"Excel TPT, tapi setiap angka bisa diklik untuk melihat dari mana asalnya, setiap parameter bisa digeser untuk melihat dampaknya, dan optimasinya dijamin optimum global."*

Tiga cara pakai yang harus didukung oleh **engine yang sama**:

| Mode | Pengguna memilih | Aplikasi menghitung |
|---|---|---|
| **Manual** | kapal per rute, alat B/M per terminal, trestle/keruk | seluruh rantai: frekuensi → armada → biaya → tambatan → investasi → unit cost |
| **Bandingkan** | satu rute | semua kandidat kapal feasible untuk rute itu, berdampingan (melihat trade-off) |
| **Optimasi** | objektif + batasan | kombinasi keputusan dengan total biaya minimum, plus penjelasan "kenapa" |

---

## 2. Pelajaran dari v1 dan prinsip v2

### 2.1 Diagnosis v1 (`apps/`)

v1 secara konsep domain sebenarnya cukup lengkap (dokumen `apps/docs/*` ~28.000 baris), tapi arah pengerjaannya membuat inti produk tidak pernah terlihat:

1. **Backend/database-first.** 6 fase habis untuk PostgreSQL + Alembic + CRUD (project, scenario, commodity, tenant, cargo flow, port, route, bathymetry, vessel). Satu-satunya hasil kalkulasi yang terlihat baru proyeksi demand. Rantai inti (frekuensi → armada → biaya → terminal → optimasi) belum ada.
2. **Navigasi berorientasi data master, bukan alur pengerjaan TPT.** Kapal & pelabuhan eksternal jadi halaman global di luar studi kasus; tab skenario berisi hal yang tidak ada di soal ("Simulasi Jaringan", "Finansial & Tarif") sementara langkah yang ada di soal (pemilihan alat B/M, fasilitas perairan, trestle vs keruk, staging investasi) belum punya tempat yang jelas.
3. **Interaksi antar variabel tidak kelihatan.** UI-nya form + tabel CRUD. Padahal nilai utama aplikasi ini justru "geser satu parameter → lihat efek berantai".
4. **Spesifikasi terlalu besar dan generik** ("professional planning platform"), sehingga agen cenderung membangun infrastruktur, bukan model TPT.
5. **Terikat environment NixOS** (`nix develop`, path `/home/...`) — tidak jalan di mesin Windows ini.

### 2.2 Prinsip v2

| # | Prinsip | Konsekuensi |
|---|---|---|
| P1 | **UI-first dengan placeholder.** Semua layar dibuat dulu dengan data contoh (kasus K15 Batam) dan angka dummy yang ditandai jelas. | Bentuk produk & alur disepakati sebelum engine ditulis. |
| P2 | **Satu dokumen kasus (Case) = satu file JSON.** Tidak ada database di awal. | Tidak ada CRUD/backend sampai benar-benar perlu. Import/export file. |
| P3 | **Engine murni (pure functions) di Python**, dipanggil UI lewat API tipis (FastAPI). Input Case → output lengkap per tahun. | Mudah dites (pytest), dekat dengan ekosistem data (openpyxl, HiGHS); tanpa database. |
| P4 | **Setiap variabel terdaftar di Registry** (id, label, satuan, rumus, dependensi, asal sheet Excel). | Peta variabel, panel "kenapa angka ini?", dan audit jadi otomatis. |
| P5 | **Golden test terhadap Excel K15** untuk bagian yang tidak terdampak temuan audit; bagian yang dikoreksi (§11) dites dengan hitungan tangan dan selisihnya vs Excel dijelaskan. **Tidak ada mode "kompatibel Excel".** | Kepercayaan terhadap angka tanpa membawa bug lama. |
| P6 | **Optimasi = koefisien hasil engine + solver MILP.** Bukan GA/Evolver. | Optimum global terjamin & bisa dijelaskan. |
| P7 | **Ikuti alur pengerjaan TPT** (Gambar 3-1 laporan K15): Muatan → Kapal → Operasi → Biaya → Terminal → Investasi → Optimasi. | Navigasi = urutan berpikir mahasiswa/perencana. |

---

## 3. Domain dalam satu halaman

```mermaid
flowchart LR
  subgraph Soal
    T[Tenant] --> FI[Muatan inbound<br/>komoditas, POL, vol awal, maks, growth, thn mulai]
    FI -->|rasio konversi| FO[Muatan outbound<br/>komoditas, POD]
  end
  FI & FO --> D[Proyeksi demand 20 th<br/>ton / TEU]
  D --> FREQ[Frekuensi & cargo per call]
  K[Kandidat kapal<br/>payload, Vs, T, LOA, GT, daya, SFOC, TCH] --> FEAS{Kompatibel &<br/>feasible?}
  P[Pelabuhan asal/tujuan<br/>draft, LOA maks, prod. B/M, jarak] --> FEAS
  FEAS --> FREQ
  FREQ --> RTD[Sea time + port time = RTD]
  A[Alat B/M KEK<br/>harga, prod., radius] --> RTD
  RTD --> N[Jumlah kapal]
  N & RTD --> SC[Biaya pelayaran<br/>BBM, TCH, pelabuhan]
  RTD --> BERTH[Tambatan & BOR KEK]
  D --> STOR[Penyimpanan<br/>CY, gudang, silo, tangki]
  K --> WATER[Fasilitas perairan<br/>kapal terbesar → kedalaman]
  B[Batimetri tapak KEK] --> DEV{Trestle vs keruk}
  WATER --> DEV
  BERTH & STOR & DEV & A --> INV[Investasi bertahap]
  SC & INV --> UC[Total cost → unit cost → PV → anuitas]
  UC --> OPT((Optimasi))
```

**Aliran muatan (flow)** adalah unit utama perhitungan: `tenant × arah (inbound/outbound) × komoditas`. Kasus K15 punya 10 flow (5 tenant × in/out). Setiap flow punya rute ke KEK, satu bentuk muatan, dan (dalam mode manual) satu kapal terpilih.

**Bentuk muatan (cargo form):** `CC` curah cair · `CK` curah kering · `PK` petikemas · `GC` general cargo. **Tipe kapal** adalah daftar per kasus (default: tanker, bulk carrier, kapal petikemas, general cargo, **LCT/tongkang**) dengan matriks kompatibilitas bentuk muatan × tipe kapal yang bisa diedit (mis. pelat baja → GC, petikemas, atau LCT).

**Armada homogen:** satu flow dilayani satu kapal terpilih (jumlah unitnya bisa >1). **Rute bolak-balik:** inbound `A-K-A`, outbound `K-F-K`; struktur data rute disiapkan supaya rute segitiga `A-K-F` bisa ditambahkan nanti.

**Terminal di KEK** dikelompokkan: **Multipurpose (MP)** melayani PK + GC + CK (HMC), **Curah cair (CC)** = jetty + MLA. Pengelompokan ini harus bisa diubah per kasus.

---

## 4. Kontrak data (isi file Case)

Semua input yang ada di Excel, dikelompokkan. Kolom "Asal" = sheet sumber di workbook K15 (kecuali disebut lain).

### 4.1 Kasus & parameter global — sheet `Model` (blok asumsi), `Investasi`
| Field | Contoh K15 | Catatan |
|---|---|---|
| nama KEK, lokasi, pelabuhan KEK | KI Batam, Batu Ampar | |
| periode tinjauan, tahun dasar | 20 th | |
| AT, WT, IT (jam/call) | 2, 2, 2 | K15 memakai total 6 jam/call |
| hari kerja/th, jam kerja/hari | 365, 24 | |
| commission days kapal/th | 365 | |
| BOR maks | 70 % | |
| MCR | 80 % | |
| % konsumsi ME/AE di laut/pelabuhan | ME laut 1, ME port 0, AE laut 0, AE port 1 | |
| harga & berat jenis BBM | MFO 18.600 Rp/l (890 kg/m³), HSD 24.000 Rp/l (832 kg/m³) | |
| jenis BBM per mesin | ME = HSD, AE = HSD | parameter (A6); K15 memakai AE = MFO |
| rasio V_ballast / Vs | 100 % | parameter global, bisa dioverride per kapal (A5); K15 memakai 130 % |
| α payload · α batas berat per TEU | 85 % DWT · 90 % DWT | dua parameter terpisah (A8) |
| kapasitas TEU default | ⌊0,85 · DWT / 20 t⌋ | dua parameter; dipakai bila `ships[].teu_capacity` kosong |
| rasio dermaga / LOA minimum | 85 % | kapal layak bila dermaga terpanjang ≥ 85 % LOA |
| kurs USD | 15.521 | |
| WACC / discount rate | 10 % | |
| eskalasi harga satuan/th | infra 1 %, alat 1 % (`Investasi!C15`, `C21`) | `escalation_infra/equipment`; dipakai hanya bila `apply_escalation` (default mati seperti Excel, A27; Tahap 8b) |
| horizon staging | pendek 1–5, menengah 6–10, panjang 11–20 | PM 51/2015 |
| masa konstruksi, lookahead | 1 th (`Investasi!C13`), tambatan 7 th, penyimpanan 5 th | tahun bangun = tahun pakai − masa konstruksi (A26) |
| pola bangun investasi | per tahap | `plans[].staging`: `phase` (default) \| `incremental` (Tahap 8b) |

### 4.2 Tenant & aliran muatan — sheet `Muatan`, `Proyeksi Muatan`
| Field | Contoh |
|---|---|
| tenant: nama, bidang | PT. Damai Sejahtera, makanan |
| flow inbound: komoditas, bentuk muatan, POL, vol awal, vol maks, satuan (ton/TEU), growth/th, tahun mulai | Jagung karung, GC, Badas, 3.000.000 t, 7.900.000 t, 5 %, th-1 |
| flow outbound: komoditas, bentuk muatan, POD, **aturan volume** | Tepung jagung, PK, Bangkok |
| aturan volume outbound | (a) rasio berat thd inbound (85 %, 55 %, 0,3 t NPI/t nikel), (b) rasio TEU (1 TEU Al = 2 TEU baja ringan), (c) volume sendiri |
| satu tenant boleh punya >1 flow per arah | K24: HSD + Avtur |

### 4.3 Komoditas & konversi ton↔TEU — sheet `Muatan`
massa jenis, stowage factor, kemasan (dimensi & berat per karung/kardus/batang, isi per kemasan), dimensi & tare petikemas 20'/40', rasio 20'/40'. Turunan: **ton per TEU** (lihat §5.1).

### 4.4 Pelabuhan eksternal (asal/tujuan) — sheet `Data Pelabuhan`, `Rute`
nama, negara, jenis terminal, **kedalaman/draft maks**, LOA maks, **produktivitas B/M** dengan mode input per pelabuhan — *total per kapal* (t/j atau TEU/j) **atau** *per alat × jumlah alat* (A3), komoditas yang dilayani, **jarak ke KEK (NM)**, AT/WT/IT khusus (opsional), tarif pelabuhan (§4.8).

**Dermaga vs LOA:** dermaga boleh lebih pendek dari kapal; kapal layak bila `dermaga terpanjang ≥ berth_loa_min_ratio · LOA` (default 85 %, wajar terutama untuk dermaga dolphin 1 dermaga 1 kapal). `max_loa_m` hanya diisi bila ada batas LOA eksplisit.

### 4.5 Tapak TERSUS di KEK — sheet `Trestle`, `Fasilitas Perairan`
profil batimetri (jarak dari garis pantai → kedalaman) dengan sumber `survei | peta_navigasi | dummy` (K15: dummy yang dikunci ke angka K15, siap diganti), harga satuan trestle (Rp/m²), keruk (Rp/m³), dermaga MP (Rp/m²), jetty CC, lebar tambatan, panjang unit tambatan (MP 300 m; CC sesuai jetty), tata letak tambatan `berth_layout` (`quay` dermaga menerus | `jetty` satu kapal satu jetty; Tahap 7a).

Perairan (Tahap 8a): lebar trestle **per terminal** `terminals[].trestle_width_m` (K15: MP 40 m `Trestle!C51`, CC 1,5 m `C60`); `trestle` = tinggi, `max_length_m` **opsional** (kosong = tanpa batas; K15 tidak punya batas — `Trestle!C50` = 500 m adalah x* batimetri dummy), `unit_price_key`; `trestle_dredge` = panjang trestle opsi trestle + keruk (K15 250 m, `C69`) + `unit_price_key` (kedalaman di ujung trestle dibaca dari batimetri, bukan diisi); kondisi perairan `waterside` (angin, arus melintang/memanjang, gelombang, eksposur, kemampuan manuver, SBNP, dasar laut, kemiringan alur, **kelas kecepatan kapal** `ship_speed_class` `cepat | sedang | lambat` (K15 `L6` = sedang), jumlah jalur, alur panjang, frekuensi tinggi, kapal tunda, **aturan kedalaman** `depth_rule` (`factor` = faktor kedalaman ÷ draft `depth_factor_of_draft`, K15 1,5 seperti Excel; `margin` = T + `depth_margin_m`, bawaan 1 m — keputusan Tahap 9a), **batas kedalaman** opsional `max_depth_m` (Tahap 8b: kapal dengan kedalaman perlu > batas gugur di kelayakan; K15 kosong)). Opsi perairan rencana `plans[].waterside_mode` (`trestle | mixed | dredge`) dan fraksi trestle θ `plans[].trestle_fraction` (opsional, menggantikan panjang trestle opsi campuran dengan θ · x*).

Investasi (Tahap 8b): `terminals[].berth_price_key` = kunci `unit_prices` harga tambatan (K15 MP `dermaga_multipurpose` Rp/m, CC `jetty_curah_cair` Rp/unit); basis harga dibaca dari kolom satuan: m → tambatan × panjang unit, m² → × lebar dermaga juga, lainnya per tambatan/jetty.

### 4.6 Kandidat kapal — sheet `Data Kapal`, `TCH`
| Field | Catatan |
|---|---|
| tipe kapal | dari daftar tipe kapal kasus (termasuk LCT/tongkang) |
| IMO, nama, klasifikasi | |
| LPP, LOA, B, T, H | T → draft check; LOA → panjang tambatan & jumlah alat |
| Vs, V ballast | V ballast = rasio global × Vs (default 100 %), atau diisi per kapal |
| DWT, payload (ton) / kapasitas TEU, GT | payload default = α · DWT; kapasitas TEU diisi manual bila data riil diketahui, kosong = rumus parameter |
| daya ME, daya AE | AE default 50 % ME |
| SFOC ME/AE | lookup dari rentang daya (tabel di sheet `Data Kapal`) |
| **TCH** | regresi linier `TCH/hari = a·ukuran + b` per tipe kapal (ukuran = DWT atau TEU), dari tabel tarif charter |

### 4.7 Alat bongkar muat — sheet `Alat BM`
nama (Liebherr LHM 180…600, EMCO Wheaton / Shanghai Eminent MLA), tipe (HMC/MLA/…), harga, **produktivitas per bentuk muatan** (GC t/j, PK box/j, CK t/j, CC t/j), radius jangkauan (m). Aturan jumlah alat per tambatan dari LOA (K15: <90 m→1, 90–160→2, 160–180→3, 180–350→4).

### 4.8 Tarif pelabuhan — sheet `Biaya Pelabuhan`
per pelabuhan (termasuk KEK): labuh (per GT per kunjungan; dalam/luar negeri), pandu (tetap + variabel per GT per gerakan), tambat (per GT per etmal; beton/dolphin), tunda (per GT range), bongkar muat (per ton / per TEU).

### 4.9 Parameter penyimpanan — sheet `Fasilitas Daratan`
per komoditas: dwelling time (hari), tinggi tumpukan/ratio, YOR/occupancy, f_area, f_bulk, A_TEU, kapasitas silo/tangki, porsi inbound yang masuk penyimpanan (K21: 50 %) dan outbound (100 %). Alat lapangan per bentuk muatan dengan `role` (`yard` = alat penumpukan, `transport` = truk dermaga–lapangan, Tahap 8a: `productivity` = muatan per rit (box/rit atau ton/rit, satuan harus sejalan dengan produktivitas alat B/M), `params.speed_kmh`, `params.unload_min` = waktu bongkar di lapangan (kosong → dari produktivitas alat lapangan bentuk muatan itu, mis. RTG); K15: truk petikemas 1 box/rit, truk curah & GC 25 t/rit, 15 km/jam, bongkar 3 menit). Acuan K15 = sheet `Fasilitas Daratan` (dirujuk `Investasi` & `Rangkuman`); `Fasilitas Daratan Rata2` tidak dirujuk sheet mana pun dan bukan acuan (keputusan Tahap 7b: 6 tier, f_area curah 1,5, tanpa faktor bruto 1,3, dozer 20 t/jam).

Harga penyimpanan (Tahap 8b, keputusan pengguna: harga = parameter yang bisa diganti): `container_yard.unit_price_key`, `general_cargo.unit_price_key`, `dry_bulk.unit_price_key` (menggantikan `silo_price_usd`), `liquid.unit_price_key`, `liquid.pipe_price_key` → kunci `unit_prices`. Bawaan K15 mengikuti Excel: CY `lapangan_penumpukan_petikemas`, GC `lapangan_penumpukan_general_cargo` (gudang dihargai sebagai lapangan GC), silo **`tanki_curah_cair`** (Excel memakai harga tangki; harga silo spesifikasi `Fasilitas Daratan!AC144` tersedia sebagai `unit_prices.silo`), tangki `tanki_curah_cair`, pipa `pipa`. Alat lapangan & truk memakai `unit_price_key` masing-masing; truk curah & truk GC = `headtruck` (Excel tidak menghargai truk, A25).

### 4.10 Skenario — Tahap 10 (tidak ada di Excel)
`Case.scenarios[]` (`Scenario`): `id`, `name`, `base` (id skenario basis; override & rencana basis diwarisi, rantai tanpa siklus), `overrides[]` (`Override`: `path` di Case — field dipisah titik, elemen list `[id|code|key|tariff_class|indeks|*]`, mis. `params.fuels[HSD].price_rp_per_l`, `flows[*].volume.growth_rate`; `mode` `set | scale | add`; `value`; `label`), `plan` (rencana tersimpan, opsional), `optimize` (optimasi ulang MILP), `note`. K15 membawa tiga skenario bawaan (keputusan 2026-11-28): **Hasil Evolver K15** (rencana kasus k15-excel), **Optimum v2** (`optimize`), **HSD +20 %** (basis Optimum v2, `scale 1,2` harga HSD, rencana optimum dikunci). Validasi `_integrity`: id unik, basis ada & tanpa siklus, rencana memakai flow/kapal/terminal/alat yang ada; jalur override divalidasi saat diterapkan.


### 4.11 Template Excel standar — Tahap 12a (versi 2: Tahap 14b)
**Versi 2 (`vesper-template-2`, Tahap 14b, keputusan pengguna 2026-12-05)** menggantikan versi 1 sepenuhnya (versi 1 ditolak dengan pesan "versi lama" + petunjuk pindah):
- **4 sheet inti** (wajib ada & berisi baris): **`Tenant & muatan`** (satu baris = satu flow; kolom `tenant.name`, `tenant.sector`, `commodity.name`, `commodity.density_t_m3`, `commodity.stowage_factor_m3_t` membentuk tenant & komoditas — id boleh kosong → id dari nama (slug); nama/nilai berbeda untuk id sama = galat; + `port_id`, volume, `kapal_rencana`, `kapal_per_fase`), **`Pelabuhan`** (+ `jarak_nm`), **`Kapal`**, **`Alat BM`**; ditambah **`Parameter`** (dulu `Kasus`: kunci–nilai, semua bernilai bawaan).
- **Opsional:** `Komoditas` (kemasan petikemas, catatan; dicocokkan lewat id atau nama, menimpa nilai dari sheet inti; export hanya menulis komoditas berkemasan/bercatatan/tak terpakai), `Terminal KEK`, `Batimetri`, `Fase` (kosong / tidak ada = acuan), `Asumsi` (kosong = tidak ada), `TCH`, `Tarif`, `Tarif tunda`, `Parameter lanjutan`. Terminal KEK kosong → terminal & batas alat acuan; alat rencana acuan dipakai bila alatnya ada di sheet Alat BM.
- **Import bertanya:** sel kosong dikumpulkan sebagai `TemplateQuestion` (id `Sheet!kolom!baris` atau `plan!alat!<terminal>`, label, sel, satuan, pilihan, usulan, alasan). **Wajib** = kolom wajib tanpa nilai bawaan (termasuk kolom volume sesuai mode; id flow diberi usulan `in.<tenant>`/`out.<tenant>`); **disarankan** = massa jenis komoditas curah/GC bersatuan ton tanpa SF (usulan: komoditas acuan sama id, atau median acuan per bentuk muatan), kapal rencana kosong (pilihan = kapal bertipe kompatibel; kosong = optimizer memilih, hasil manual flow itu `incomplete`), panjang dermaga pelabuhan kosong (LOA tidak dicek), alat rencana terminal yang belum ada (pilihan = alat terminal itu). `POST /api/template/import` → `{case: null, questions}` bila ada yang belum dijawab; `POST /api/template/resolve` `{file_b64, answers}` mengisikan jawaban ke sel (seperti diketik) lalu membaca ulang → kasus atau pertanyaan sisa. Galat format tetap 422 per sheet/baris/kolom. Tanpa `ask` (skrip, test): wajib = galat, disarankan = usulan dipakai + peringatan (tanpa usulan dibiarkan kosong).
- **Layar 0:** dialog *Lengkapi data import* (per sheet; wajib bertanda merah, disarankan terisi usulan; desimal koma/titik; tombol impor terkunci sampai yang wajib terisi; Esc/Batal = kasus aktif tidak berubah).
- **Skrip ekstraksi** K21/K24 memakai `v2_tables` (Tenant/Komoditas/Muatan bentuk model → sheet `Tenant & muatan`); hasil ekstraksi identik dengan versi 1.

Uraian versi 1 di bawah tetap berlaku untuk hal yang tidak disebut di atas (kunci kolom dari model, Parameter lanjutan, TCH, Tarif, rute otomatis, round trip setara secara hasil).

Keputusan pengguna (2026-11-29; §13 no. 16): input Excel memakai **satu template standar Vesper yang sederhana**, bukan pemetaan sel tiap workbook mahasiswa (layout tiap kelompok berbeda). Workbook kelompok (K21, K24, …) dipindahkan ke template dengan skrip sekali pakai yang mencatat sel sumber (Tahap 12b/12c). Kode: `engine/src/tpt_engine/template/workbook.py`; versi `vesper-template-1` di `Petunjuk!B1`.

- **Sheet tabel** (satu baris = satu elemen; baris 1 = kunci kolom = jalur field model, baris 2 = satuan & keterangan dari model, data mulai baris 3; kepala kolom dibuat otomatis dari model `Case` sehingga selalu selaras skema): `Fase` (horizon.phases; template kosong sudah berisi pendek/menengah/panjang acuan), `Tenant`, `Komoditas` (kemasan `packaging.*`), `Muatan` (flows; volume independen atau rasio; + `port_id`, `kapal_rencana`, `kapal_per_fase` dipisah `;`), `Pelabuhan` (ports + `jarak_nm`), `Kapal`, `Alat BM` (`productivity.<bentuk>.unload/load/unit` per bentuk muatan), `Terminal KEK` (+ `alat_rencana`, `max_per_berth` → `equipment_rules.max_per_berth`), `Batimetri`, `Asumsi`. Daftar pilihan (validasi data, peringatan saja) untuk Literal & rujukan antar-sheet / kode acuan (sheet `Daftar`: bentuk muatan, tipe kapal, kelas tarif, BBM, kunci harga satuan).
- **Sheet `Kasus`** (jalur | nilai | satuan | keterangan): semua field skalar `meta`, `horizon`, `params` (termasuk `container.*`, `economic_life.*`, `fuels[KODE].*`), `kek_site` (nama, trestle, keruk, kondisi perairan, aturan kedalaman), `storage` (porsi inbound/outbound, parameter per bentuk muatan), dan `plans[0]` (nama, mode perairan, θ, staging) — ±120 baris. Kosong = None (field opsional saja; wajib → galat).
- **Rute** dibuat otomatis: bolak-balik KEK ↔ pelabuhan, jarak `jarak_nm`, bermuatan ke KEK untuk inbound / dari KEK untuk outbound; id `rt.<pelabuhan>` (atau `.in`/`.out` bila satu pelabuhan dipakai dua arah). Rute bukan bolak-balik satu pelabuhan (segitiga, §12) tidak terwakili → peringatan export.
- **Acuan** (`cases/k15-batam.json`, env `TPT_TEMPLATE_BASE`): bagian yang tidak ada di template — bentuk muatan, tipe kapal (titik TCH: sheet `TCH` opsional), kompatibilitas, BBM per pita daya, aturan alat per LOA, tarif pelabuhan (sheet `Tarif` & `Tarif tunda` opsional), alat lapangan, harga satuan investasi — diambil dari acuan; diubah lewat sheet **`Parameter lanjutan`** (jalur | nilai; bahasa override §4.10, mode set, diterapkan terakhir sehingga juga bisa menimpa Kasus). Export kasus yang berbeda dari acuan menulis selisih skalar (dicocokkan per id/code/key/tariff_class atau indeks) ke sheet itu; selisih list yang beda jumlah/kunci elemen dicatat sebagai peringatan di `Petunjuk` (pakai JSON). Skenario & rencana selain plans[0] tidak ada di template.
- **Import** (`POST /api/template/import`, body = file .xlsx): cek versi → tabel → minimal satu baris di Fase/Tenant/Komoditas/Muatan/Pelabuhan/Kapal/Alat BM/Terminal KEK → rute & rencana → Kasus & Parameter lanjutan (galat jalur per baris) → `Case.model_validate`; galat dikembalikan per **sheet / baris / kolom** (422 `TemplateIssue`), galat integritas lintas sheet dipecah satu per masalah dengan sheet tebakan dari awalan pesan. Angka dari Excel disimpan 15 digit (selisih float ≤ 1e-15 relatif).
- **Sheet `TCH`** (opsional, Tahap 12b): satu baris = satu titik `ship_types[tipe].tch_points` (ship_type, label, size, usd_per_day); tipe kapal yang muncul menggantikan titik acuan tipe itu, sheet kosong / tidak ada = acuan (template lama tetap terbaca). Export menulis semua titik, sehingga selisih TCH tidak lagi jadi peringatan.
- **K21** (Tahap 12b, §11.2): `tools/extract_k21.py` mengisi template dari sel K21 lalu membacanya dengan `read_template` (acuan K15) — jalur yang sama dengan import pengguna — dan menempel refs sel sumber. `write_template(K15, K21)` tanpa peringatan; round trip K21 setara secara hasil.
- **Sheet `Tarif` & `Tarif tunda`** (opsional, Tahap 12c): buku tarif jasa kepelabuhanan — `Tarif` satu baris per kelas (kode bebas, mis. satu kelas per pelabuhan; labuh, pandu, tambat beton/dolphin, B/M per ton/TEU, DN & LN), `Tarif tunda` satu baris per kelas × rentang GT (gt_min, gt_max, tetap & variabel DN/LN). Bila `Tarif` berisi baris, seluruh kelas acuan diganti; rentang GT tunda = rentang yang muncul di `Tarif tunda` dan setiap kelas wajib punya semua rentang (galat per kelas). Kosong / tidak ada = acuan. Export menulis seluruh buku tarif, sehingga `tariffs` tidak lagi muncul di `Parameter lanjutan`.
- **K24** (Tahap 12c, §11.3): `tools/extract_k24.py` (pola K21) mengisi template termasuk `TCH`, `Tarif`, `Tarif tunda`; `write_template(K15, K24)` tanpa peringatan; round trip setara secara hasil.
- **Round trip** (keputusan: setara secara hasil): `read(write(kasus))` → `calculate()` identik; refs Excel tidak ikut. K15: semua variabel sama, NPV Rp 105,179 T.
- **API & UI**: `GET /api/template` (kosong: tabel kosong, Kasus & Fase berisi nilai acuan), `POST /api/template/export` (kasus kerja → template, nama `<id>_<label>_template_<tanggal>.xlsx`); layar 0: **Unduh template Excel**, Import file menerima `.json` (validasi §9.5) dan `.xlsx` (template; galat `Sheet!KolomBaris — pesan`); layar 11: export **Template input Excel**.

---

### 4.12 Soal latihan kasus contoh — Tahap 15
Keputusan pengguna (2026-12-06, dialog): **berkas pendamping**, kunci jawaban **ditampilkan saat diminta**, soal **Bagian A + B**, tahap dipecah **15a** (format, kunci engine, UI, soal K15) dan **15b** (soal K21 & K24).
- **Berkas:** `cases/<id>.soal.json` (model `tpt_engine.exercise.Exercise`): `case_id` (= nama berkas kasus), `title`, `brief` (paragraf teks penugasan), `given` (data yang diberikan, butir dengan rujukan layar), `parts` (judul Bagian A/B), `questions` (`id`, `part`, `text`, `answer`, `hint?`, `excel_note?`). Bukan bagian `Case`: kasus tetap bersih dan tidak ikut export/template; `GET /api/cases` mengabaikan `*.soal.json` dan menambah `has_exercise`.
- **Bagian A (dasar)** = rantai manual dengan rencana kelompok (plan pertama kasus); **Bagian B (lanjut)** = optimasi & skenario tersimpan.
- **Jenis jawaban:** `value` (variabel registry + kunci flow/terminal/kapal/`total`/kelompok + tahun; `percent` untuk rasio) dari `calculate()`; `optimum` (`ship`/`equipment` per flow/terminal, `mode`, `npv`, `baseline_npv`, `saving`, `saving_pct`) dari `optimize_case` (MILP opsi bawaan, satu kapal per flow, tanpa per mode & penjelasan); `scenario` (KPI skenario kasus, opsional selisih terhadap skenario lain `delta_from`).
- **Kunci tidak disimpan:** `answer_key` menghitungnya dari **kasus asli** `cases/<id>.json` (bukan editan UI) setiap diminta → selalu sinkron dengan rumus; badge audit = `audit` variabel registry, `excel_note` menjelaskan perbedaan dengan workbook kelompok (A#). Validasi `check_exercise`: id variabel ada di registry, kunci & skenario ada di kasus, tahun dalam horizon, jawaban `value` hanya di Bagian A, id unik.
- **API:** `GET /api/cases/{id}/exercise` (404 bila tanpa soal), `GET /api/cases/{id}/exercise/key?part=A|B` → `ExerciseKey` (`items`: nilai, satuan, jenis tampilan, audit, galat per pertanyaan; `source`; `seconds`). K15: Bagian A < 0,1 s, Bagian B ±10–12 s.
- **UI (revisi pengguna 2026-12-06):** soal tidak ditaruh di layar 0/1 (membuat layar itu janggal) tetapi di **layar baru 12 · Latihan soal** (grup sidebar *Latihan*, posisi sebelum terakhir; Peta variabel pindah ke 13): teks penugasan, data yang diberikan, pertanyaan per bagian, tombol *Lihat kunci Bagian A/B* → nilai `dihitung` + badge audit + catatan Excel; nilai variabel membuka laci jejak; catatan bila kasus kerja sedang diubah/skenario dimuat; kasus tanpa soal → daftar kasus yang punya soal. Layar 0 dan 1 tidak berubah. Soal kasus bawaan dibundel web (`mock/exercises.ts`) agar tampil tanpa API; kunci butuh API.
- **Aturan isi:** teks ditulis ulang dari data kasus (bukan kutipan laporan kelompok), tanpa nama/NRP mahasiswa (dites: tanpa deret 10 digit). Sekaligus nama mahasiswa dihapus dari `meta.description` K15/K21, skrip ekstraksi, dan tabel sumber §11 (riwayat git lama masih memuatnya).
- **K15 (15a):** 13 pertanyaan Bagian A (volume in.damai th 10, payload AETOS, frekuensi/RTD/jumlah kapal in.damai th 10, kapal in.fantasi th 20, biaya per TEU out.fantasi th 10, tambatan & BOR MP th 20, tangki th 20, trestle MP, NPV rencana, levelized unit cost ton) + 8 Bagian B (mode perairan, kapal in.damai & in.fantasi, alat MP, NPV optimum, penghematan Rp & %, kenaikan NPV skenario HSD +20 %).

### 4.13 Mode wizard & inti pembentuk kasus — Tahap 16
Keputusan pengguna (2026-12-06, dialog): **inti pembentuk kasus tanpa openpyxl**; tahap dipecah **16a** (inti + endpoint + langkah input + prefill + draft) dan **16b** (Solve hitung + optimasi, rangkuman, poles responsif & aksesibilitas); kapal & alat dari **pustaka gabungan kasus contoh + isian sendiri**; wizard = **pop-up** (alur kerja alternatif yang sederhana) dari *Kasus baru* di layar 0 dan tombol **Wizard** di bar atas (dibuka lagi kapan saja, bisa diisi dari kasus aktif).
- **Satu sumber pembentuk:** `template/book.py` — buku sel di memori (`Book`/`Sheet`, meniru bagian kecil openpyxl yang dipakai pembaca). `read_template` (xlsx) kini hanya adapter: nilai sel disalin ke `Book` lalu dibaca **`read_book`** (inti: tabel, tenant & komoditas dari nama, rute otomatis, acuan, pertanyaan wajib/disarankan, validasi Case). Wizard (`template/wizard.py`) menata isian menjadi `Book` berbentuk template v2 (`book_from_rows`: kepala kolom baris 1, data mulai baris 3, Parameter/Parameter lanjutan kunci–nilai) lalu memanggil `read_book` yang sama — tidak ada logika pembentuk di web atau endpoint. Prefill dari kasus (`case_rows`) memakai penulis template yang sama (`write_template`) → `rows_from_book`. Bukti: K15/K21/K24 lewat jalur wizard (JSON) = jalur xlsx, `Case` identik (`test_wizard.py`).
- **Perbaikan inti (berlaku juga untuk import Excel):** mode volume kosong disimpulkan dari kolom yang terisi (rasio bila `basis_flow_id`/`ratio` ada, selain itu independen); `meta.source_files` acuan tidak ikut ke kasus hasil template/wizard (dikosongkan); nilai Parameter/Parameter lanjutan yang bentuknya tidak didukung → galat sel (sebelumnya 500).
- **Isian wizard (`WizardRows`):** `sheets` (nama sheet → baris, kunci kolom template), `parameters` (jalur Parameter → nilai; kosong = acuan), `advanced` (Parameter lanjutan). Kolom yang tidak ditampilkan tetap tersimpan di baris dan ikut dikirim (prefill dari kasus tidak kehilangan data). Pertanyaan bertipe sel (`Sheet!kolom!baris`, baris = 3 + indeks baris wizard) dijawab dengan mengisi sel; "biarkan kosong" (disarankan) dan pertanyaan non-sel (`plan!alat!<terminal>`) disimpan di `answers`; jawaban sel yang selnya kemudian terisi tidak dikirim.
- **API:** `GET /api/wizard/schema` (kolom sheet inti + Fase dari model — sama dengan template —, pilihan daftar acuan, Parameter langkah 1 + nilai acuan, terminal acuan, pustaka kapal & alat gabungan `cases/*.json` dedup per id dengan asal kasus; di-cache per waktu ubah berkas), `POST /api/wizard/rows` `{case}` → isian, `POST /api/wizard/build` `{rows, answers}` → `{case | null, questions, issues, warnings}` (selalu 200; galat per sheet/baris/kolom di `issues`).
- **Langkah (pop-up):** 0 Mulai (lanjutkan draft · dari kasus aktif · dari kasus contoh K15/K21/K24 · kosong), 1 Kawasan & horizon (identitas wajib untuk kasus kosong, horizon, masa konstruksi, BOR maks, kurs, harga HSD/MFO, discount rate, mode perairan rencana; tabel Fase opsional = acuan bila kosong), 2 Tenant & muatan (tombol *Isi id flow otomatis* = `in|out.<tenant>`), 3 Pelabuhan (tombol tambah pelabuhan yang dirujuk flow), 4 Kapal (pustaka centang + filter tipe + kapal sendiri), 5 Alat B/M (pustaka per terminal + alat sendiri; kolom produktivitas untuk bentuk muatan yang dipakai flow), 6 Periksa & buat (semua galat/pertanyaan + tombol *perbaiki/ke langkah*; *Buat kasus & buka* → `openCase`, layar 1). Bagian lain (terminal KEK, batimetri, tarif, TCH, harga satuan, penyimpanan) = acuan K15, disebut di layar.
- **Validasi:** lokal per sel saat *Lanjut* (wajib, angka; koma = desimal Indonesia, tanpa koma = titik desimal) memblokir langkah; pemeriksaan engine (`/wizard/build`, debounce 0,5 s) tampil sebagai *Catatan engine* di langkah yang sheet-nya bersangkutan (tidak memblokir *Lanjut*, karena rujukan ke langkah berikutnya belum terisi); kasus dibuat hanya bila tanpa galat dan pertanyaan terjawab.
- **Draft:** `localStorage` `tpt-planner.wizard` (isian, jawaban, langkah) tersimpan otomatis; kasus aktif baru diganti saat *Buat kasus*. Tutup / Esc = draft tetap. Latar belakang `inert` selama pop-up terbuka.
- **Solve & rangkuman (Tahap 16b):** langkah 7 *Solve* → `POST /api/wizard/solve` `{case, time_limit}` (`template/wizard.solve`): `calc` rencana isian (KPI hanya bila lengkap; flow tak terhitung dilaporkan), `optimize_case` MILP opsi bawaan tanpa per mode & penjelasan (sama dengan skenario `optimize`), rencana optimum dijadikan `plans[0]` (id `<rencana>-optimum`, rencana isian tetap `plans[1]`) lalu dihitung ulang (`kpi_of`, BOR tahun akhir). Batas waktu 30/60/120 s (bawaan 60 s, cukup untuk K15 ±6 s di mesin dev; VPS 1 vCPU lebih lambat). Progres = detik berjalan + bilah terhadap batas waktu + tahap; *Batal* memutus tunggu di browser (server menyelesaikan sampai batas waktu). Catatan baseline optimizer disembunyikan bila rencana isian memang belum lengkap. Hasil Solve hanya berlaku untuk isian yang sama (isian berubah → harus dijalankan ulang). Langkah 8 *Rangkuman* (badge `dihitung`): NPV optimum, NPV rencana isian & penghematan (bila lengkap), mode perairan, levelized unit cost ton/TEU, investasi total, kapal tahun akhir, tambatan & BOR akhir per terminal terpakai, tabel kapal per flow & alat per terminal, status optimum terbukti/batas waktu; tombol *Export JSON*, *Export template Excel* (`/template/export`), *Buka di mode lengkap* (layar 9). K15: optimum Rp 102,63 T vs rencana Rp 105,18 T (−2,43 %, keruk) = §6.4.
- **Responsif & aksesibilitas (16b):** pop-up layar penuh di ponsel, tile & tabel menyesuaikan / bergulir horizontal; tombol *Wizard kasus* di panel menu ponsel (tombol bar atas hanya ≥ 768 px); judul langkah tersembunyi (`sr-only`) menerima fokus saat berpindah langkah & indikator langkah digulir ke langkah aktif; fokus kembali ke tombol pembuka saat ditutup; progres Solve `aria-live`; latar `inert`. axe-core (WCAG 2 A/AA) atas pop-up di semua langkah, terang & gelap, desktop & ponsel: 0 pelanggaran.

## 5. Rantai kalkulasi (kanonis)

Setiap baris tabel di bawah = satu variabel di registry (`engine/src/tpt_engine/registry.py`, §9.3); id registry dipakai UI untuk jejak.

Notasi: flow `f`, tahun `t`, kapal `k`, alat `e`, terminal `τ ∈ {MP, CC}`. Semua output per tahun kecuali disebut lain. ⌈·⌉ = ROUNDUP, ⌊·⌋ = ROUNDDOWN.

### 5.1 Demand & konversi muatan
| Variabel | Rumus | Asal |
|---|---|---|
| `D[f,t]` demand | 0 jika t < t₀; `V₀` di t₀; `min(Dmax, D[t-1]·(1+g))` | Proyeksi Muatan |
| outbound | `r · D_in[t]` (aturan volume §4.2) | Proyeksi Muatan |
| `nBox` per TEU | `min(⌊Lc/l⌋·⌊Wc/w⌋·⌊Hc/h⌋, ⌊NetMax/w_box⌋)` | Muatan |
| `tonPerTEU` | `nBox · w_box` bila ada data kemasan; selain itu `Vc/SF` (atau `Vc·ρ`); selalu ≤ `NetMax` | Muatan |
| `NetMax` | `min(payload kontainer, 0,9·DWT_k / TEU_k − tare)` → **bergantung kapal** | Muatan |
| `D_TEU` | `⌈D_ton / tonPerTEU⌉`; flow yang sudah dalam TEU: `⌈D⌉` — dibulatkan **sekali**, setelah proyeksi kontinu (A12) | Proyeksi Muatan |

**Implementasi Tahap 4 (2026-11-22)** — `tpt_engine/calc/demand.py` (`demand_base`, `demand_ratio`, `project_flows`), `calc/cargo.py` (`net_max`, `box_per_teu`, `ton_per_teu`, `demand_unit`), `calc/vessel.py` (`teu_capacity`, didahulukan dari Tahap 5 karena dipakai NetMax), orkestrasi `calc/run.py` (`calculate(case, modules, plan_id, ship_by_flow)`). Variabel bergantung kapal memakai kapal per flow dari plan (default plan pertama kasus) + override dari UI. `D` disimpan kontinu dalam satuan flow; `V₀` ikut dibatasi `Dmax`; rantai flow rasio boleh bertingkat (siklus ditolak). Kemasan dimuat sesuai orientasi input (tanpa rotasi). Validasi K15 (`tests/test_calc_demand.py`): 6 flow ton & proyeksi out.fantasi = Excel persis; tonPerTEU tepung jagung/terigu/aluminium = Excel; selisih hanya A12 (out.damai th-1 +1 TEU, in/out.fantasi ≤ 6 TEU). Baja ringan: Excel memakai SF 0,6 (`Muatan!C75`, tidak ada di kasus) → 9,749 t/TEU; engine dari kemasan batang → 2.156 batang = 9,745 t/TEU (tidak di golden; flow TEU sehingga tak memengaruhi D).

### 5.2 Kandidat & kelayakan kapal
| Variabel | Rumus |
|---|---|
| `payload[k]` | GC/CK/CC: `α·DWT` (α 0,85–0,9), dibatasi `V_k·ρ` bila kapasitas ruang muat `cargo_capacity_m3` diisi (Tahap 12c); PK: `teu_capacity` atau `⌊0,85·DWT / 20⌋` (mode `per_teu`: cek `TEU·tonPerTEU ≤ 0,9·DWT` lewat NetMax; mode `per_ship`: `min(TEU_k, ⌊α·DWT / (t/TEU + tara)⌋)`) |
| `compatible[f,k]` | tipe kapal k ∈ tipe yang diizinkan untuk bentuk muatan f (matriks, bisa diedit) |
| `feasible[f,k]` | compatible ∧ `T_k ≤ draft pelabuhan eksternal` ∧ `dermaga terpanjang ≥ 0,85·LOA_k` ∧ `LOA_k ≤ max_loa` (bila diisi) ∧ (opsional) `T_k·(1+UKC) ≤ kedalaman rencana KEK` |
| `nEq[k]` | jumlah alat/tambatan dari tabel rentang LOA |
| `reach_ok[k,e]` | radius alat ≥ kebutuhan jangkauan (≈ B kapal + margin) — **ditunda ke Tahap 7** (margin belum ada di kasus) |

**Implementasi Tahap 5 (2026-11-22)** — `calc/vessel.py`: `payload` (TEU = kapasitas TEU efektif; ton = isian atau α·DWT; cek berat per TEU sudah dijamin NetMax §5.1), `compatible`, `feasibility` (per pelabuhan eksternal di rute: draft, dermaga terpanjang ≥ rasio·LOA, LOA maks; panjang dermaga kosong → LOA tidak dicek, dicatat sebagai *notes*; kedalaman KEK tidak membatasi karena dirancang mengikuti kapal di Tahap 8), `n_equipment` (rentang `[min, max)`, di atas rentang terakhir = rentang terakhir, dibatasi `max_per_berth` terminal), `ballast_speed`. Kecepatan = Vs kapal; keputusan kecepatan (dv.speed, I2) **ditunda** (keputusan pengguna).

**Generalisasi Tahap 12c (K24, keputusan pengguna 2026-11-29)** — (1) `ships[].cargo_capacity_m3` (opsional): payload ton = `min(α·DWT atau payload_t, V_k·ρ_komoditas)`; tanpa V atau ρ tidak berubah (K15/K21 tetap). (2) `params.teu_weight_mode`: `per_teu` (bawaan, K15 A8) = NetMax `α·DWT/TEU − tara` membatasi isi tiap TEU, kapal penuh TEU; `per_ship` (K24) = kontainer diisi sampai payload kontainer (NetMax = `max_net_t`), jumlah TEU per call `min(TEU_k, ⌊α·DWT / w⌋)`, `w` = t/TEU + tara (flow ton) atau `teu_nominal_weight_t` (flow TEU). K24: kabel 6 gulungan/TEU = Excel (mode `per_teu` memberi 2 gulungan → TEU kabel 3×).

### 5.3 Operasi pelayaran — sheet `Model` baris 28–235
| Variabel | Rumus | Satuan |
|---|---|---|
| `F_req` frekuensi | `⌈D / payload⌉` | call/th |
| `q` cargo per call | mode *full-load*: `payload`; mode *interval*: `D / F` | ton/TEU |
| `tPortKEK` | `q / (prod_e,form · nEq) / 24` | hari/call |
| `tPortExt` | `q / prodTotal_port / 24`; `prodTotal` = angka total per kapal **atau** `prod_per_alat · nAlat_port`, sesuai mode input pelabuhan (A3) | hari/call |
| `tFix` | `(AT+WT+IT)/24` | hari/call |
| `tSea` | `(jarak/Vs + jarak/V_ballast) / 24` | hari/call |
| `RTD` | `tSea + tPortKEK + tPortExt + tFix` | hari |
| `F_max` per kapal | `⌊CD / RTD⌋` (K15 memakai ⌈⌉ — temuan audit) | call/kapal/th |
| `N_ship` | `⌈F_req / F_max⌉` | unit |
| `lamaKonsumsi` | `q / (D/365)` | hari stok per pengapalan |
| utilisasi kapal (metrik) | `F_req / (N_ship · F_max)` | – |

**Implementasi Tahap 5 (2026-11-22)** — `calc/voyage.py` + `run.voyage_chain`. Terminal flow = terminal KEK yang melayani bentuk muatannya; alat = `plan.equipment_by_terminal` (+ override). Arah: inbound = bongkar di KEK / muat di asal, outbound sebaliknya (`ProdRate.unload/load`). Laju dikonversi ke satuan kapal: box/j → TEU/j lewat `share_20ft` (TEU per box = s + 2(1−s); K15 = 1), t/j ↔ TEU/j lewat tonPerTEU. Pelabuhan eksternal = ujung non-KEK leg bermuatan; `tSea` = Σ leg (Vs bila bermuatan, V ballast bila kosong). `tFix` sekali per call. Tahun tanpa demand: semua seri 0 (seperti Excel). Excel menyimpan port time sebagai hari/tahun (`Model!M68`, `M82`) dan `tFix` di dalam port time per call (`M182`); engine hari/call. Validasi (`tests/test_calc_voyage.py`, `tests/excel_k15.py`, `tools/diff_k15.py`): tiruan rumus Excel mereproduksi golden K15 persis (10 flow × 11 seri × 20 th), dan tiruan yang sama + koreksi A1, A2, A3, A5, A10, A13 + D_TEU engine (A12) = engine persis → setiap selisih vs Excel terjelaskan. Contoh tahun pertama: jumlah kapal berubah di in.baru (4→5, A5), out.damai & out.fantasi (3→4, A3), out.esa (2→1, A2), out.baru (3→4, A10).

### 5.4 Biaya pelayaran — sheet `Model` 246–338, `TCH`, `Biaya Pelabuhan`
| Variabel | Rumus |
|---|---|
| BBM ME | `P_ME · MCR · SFOC_ME · tSea·24 · F · %ME_laut` (+ porsi di pelabuhan) → liter via berat jenis → × harga; **F = frekuensi aktual** (A9), jenis BBM = parameter (default HSD) |
| BBM AE | `P_AE · SFOC_AE · (tPort+tFix)·24 · F · %AE_port` → liter → × harga; jenis BBM = parameter (default HSD) |
| Voyage cost | BBM ME + BBM AE |
| TCH | `(a_tipe·ukuran_k + b_tipe) · kurs · CD · N_ship` |
| Biaya pelabuhan | `F · Σ_{pelabuhan∈{ext, KEK}} [labuh(GT) + pandu(GT, gerakan) + tambat(GT, etmal) + tunda(GT) + B/M(q)]` |
| **Shipping cost** | voyage + TCH + biaya pelabuhan (+ CHC bila dipisah) |
| biaya pelayaran per satuan (metrik) | `shipping cost / D`, satuan flow (A7) — kolom Rp/t layar 6–7 |

**Implementasi Tahap 6 (2026-11-22)** — `calc/shipcost.py` + `run.cost_chain`; modul API `shipcost` (menarik `voyage`, `demand`).
- **BBM:** `P · MCR · SFOC · 24 · (tSea · porsi laut + (tPort + tFix) · porsi pelabuhan) · F ÷ berat jenis`, satu rumus untuk ME dan AE — MCR = faktor beban kedua mesin (K15: porsi ME laut 1/pelabuhan 0, AE laut 0/pelabuhan 1 → identik dengan Excel, yang mengalikan MCR ke AE). SFOC dari rentang daya (rentang terakhir dengan `min_kw ≤ P`, seperti MATCH Excel), P_AE default 50 % P_ME. Berat jenis & harga dari `params.fuels` sesuai `me_fuel`/`ae_fuel` (A6, default HSD). F = frekuensi aktual (A9).
- **TCH:** regresi linier kuadrat terkecil per tipe kapal (= SLOPE/INTERCEPT Excel); ukuran = DWT, atau kapasitas TEU efektif untuk tipe `size_basis = teu`; biaya = tarif · kurs · CD · N_ship. Tipe dengan < 2 titik tarif (LCT) → galat data. Tarif TCH & SFOC = Excel untuk ke-41 kapal (dites).
- **Biaya pelabuhan per call** (keputusan pengguna 2026-11-22): labuh/GT per kunjungan; pandu & tunda `(tetap + var·GT) × 2 gerakan` (masuk + keluar; tunda per rentang GT); tambat `tarif/GT/etmal · GT · ⌈tPortExt⌉ etmal` (lama sandar di pelabuhan itu, dibulatkan ke etmal); B/M `q × tarif per ton` (atau per TEU untuk petikemas) **masuk** shipping cost. Pelabuhan luar negeri memakai kolom USD × kurs (A14). TERSUS KEK `port_charges = none` → 0; bila `tariff`, kelas `kek_site.tariff_class`, dalam negeri, beton, lama sandar `⌈tPortKEK⌉`. Biaya per tahun = per call × F (A11). Rincian per komponen ikut di respons (`port_breakdown`).
- **Eskalasi biaya pelayaran** (Tahap 12c, K24 A61; keputusan pengguna 2026-11-29 "jadikan parameter, pilih komponen"): `params.shipping_escalation` e (bawaan 0) × komponen `escalate_fuel` (bawaan ya), `escalate_tch`, `escalate_port`; biaya tahun operasi ke-t × `(1 + e)^(t−1)` (tahun pertama tanpa kenaikan, seperti `Model Hitung Baru!Z477`); berlaku juga di optimizer (memakai `cost_chain`).
- **Kelas tarif** (Tahap 12c): `tariff_class` = kode bebas (1–40 karakter), bukan lagi hanya kelas PP utama/1–5; K24 memakai satu kelas per pelabuhan (§4.11 sheet `Tarif`).
- **Validasi:** tiruan rumus Excel (`tests/excel_k15.py`) mereproduksi golden BBM, TCH, biaya pelabuhan, shipping cost persis (toleransi 1e-6 karena konstanta liter/ton Excel dibulatkan) dan tiruan + koreksi A6, A9, A11, A14, A15 (+ koreksi Tahap 5) = engine persis; hitungan tangan in.damai (Badas, dalam negeri) & out.damai (Bangkok, luar negeri).

### 5.5 Terminal KEK: tambatan, BOR, alat — sheet `Model` 104–152, 361–377
| Variabel | Rumus |
|---|---|
| `shipDays[f]` | `F · (tPortKEK + IT)` — bongkar muat + idle time di tambatan; AT & WT tidak menempati tambatan (A17) |
| `berthDaysReq[f]` | dermaga menerus (`berth_layout = quay`): `⌈shipDays · LOA_k / L_unit,τ⌉`; jetty: `⌈shipDays⌉` (satu kapal satu jetty, A16) |
| `nBerth[τ]` | `⌈Σ_f∈τ berthDaysReq / (BOR_max · WD)⌉`, tidak pernah turun (tambatan yang sudah dibangun tetap ada) |
| `BOR[τ]` | `Σ berthDaysReq / (nBerth · WD)` (= `Σ shipDays / (nBerth · (Σ shipDays / Σ berthDaysReq) · WD)` Excel) |
| panjang dermaga | `nBerth[τ] · L_unit,τ` (jetty: panjang platform per jetty) |
| `nAlat[τ]` | `nBerth[τ] · nEq(kapal terpanjang yang melayani τ tahun itu, kumulatif)`; penambahan per tahun |

**Implementasi Tahap 7a (2026-11-23)** — `calc/terminal.py` + `run.terminal_chain`; modul API `terminal` (menarik `voyage`, `demand`), nilai per flow (`terminal.ship_days`, `terminal.berth_days`) dan per terminal (`terminal.n_berth`, `bor`, `berth_length`, `n_equip`, kunci = id terminal). Input baru `kek_site.terminals[].berth_layout` (`quay | jetty`; K15: MP quay, CC jetty). Keputusan pengguna: shipDays + IT (A17), jetty satu kapal satu jetty (A16). Kebutuhan per tahun saja; jadwal bangun dengan masa konstruksi & lookahead (`horizon.construction_lead_years`, `berth_lookahead_years`) dipindah ke §5.8 (Tahap 8). Validasi: tiruan Excel `excel_terminal` = golden `Model!K101:AD363` (ship-days, berth-days, tambatan, BOR, alat MP/CC) dan tiruan + koreksi (A2, A10, A16, A17 di atas koreksi flow) = engine; hitungan tangan MP tahun 8. Penyimpanan (§5.6) = Tahap 7b (lihat §5.6).

### 5.6 Penyimpanan — sheet `Fasilitas Daratan`
| Fasilitas | Rumus (Q = porsi masuk · D per flow, TEU untuk petikemas; Tdw = lama konsumsi tahun itu) |
|---|---|
| Lapangan penumpukan PK | `A = (1 + porsi kosong) · Q_TEU · Tdw · A_TEU / (365 · H_ratio · YOR)`; ground slot `= (1 + porsi kosong) · Q·Tdw / (365 · H_ratio · YOR · tier maks)` |
| Gudang/lapangan GC | `A = Q · Tdw · f_area · f_bulk / (365 · ρ · H · SOR)` |
| Curah kering (silo; lapangan alternatif) | `V_silo = faktor bruto · Q·Tdw·Rc / (365·ρ·SOR)`, `nSilo = ⌈V / (cap · rasio isi)⌉`; lapangan `A = f_area · V_netto / H` |
| Curah cair (tangki) | `V = Q · Tdw / (365 · ρ · occupancy)` per produk, `nTangki = ⌈V/cap⌉` per produk |
| Alat lapangan (`role = yard`) | `⌈Σ_bentuk Q (petikemas × (1 + porsi kosong)) / (produktivitas · utilisasi · WD · jam/hari)⌉` — satu armada per bentuk muatan |
| Truk dermaga–lapangan (`role = transport`, Tahap 8a) | per alat B/M `⌈siklus / t_muat⌉`, `t_muat = 60 · muatan per rit / laju alat B/M` (bongkar untuk inbound, muat untuk outbound; maks antar flow aktif), `siklus = t_muat + 2 · jarak / kecepatan · 60 + t_bongkar lapangan` [menit]; × alat B/M aktif `min(nAlat[τ], nEq_maks · ⌈Σ shipDays bentuk itu / WD⌉)`; jarak = panjang trestle desain terminal (opsi rencana); tidak pernah turun (A25) |
| Pipa dermaga–tangki (`storage.pipeline`, Tahap 8b) | per flow curah cair sejak pertama aktif: `trestle desain terminal + LOA kapal flow · jetty[τ]` (aturan `Fasilitas Daratan!F239:F240`; Excel memakai trestle opsi keruk 250 m, A30); tidak pernah turun |

Dengan Tdw = lama konsumsi = `q / (D/365)`, stok `Q · Tdw / 365` = **satu muatan per call**: luas/volume mengikuti ukuran kapal (I1), bukan langsung demand. Kapasitas terpasang per fasilitas (kunci `total`) = Σ flow, tidak pernah turun.

**Implementasi Tahap 7b (2026-11-23)** — `calc/storage.py` + `run.storage_chain`; modul API `storage` (menarik `voyage`, `demand`). Variabel per flow + kunci `total` per fasilitas: `storage.dwell`, `throughput`, `cy`, `cy_slots`, `gc`, `bulk`, `bulk_area`, `silos`, `liquid`, `tanks`; `storage.yard_equipment` berkunci id alat (RTG, forklift, dozer). Input baru `storage.yard_equipment[].role` (`yard | transport`). Keputusan (opsi rekomendasi, pengguna melanjutkan tanpa memilih): golden = sheet `Fasilitas Daratan`; dwell per tahun (A18); alat lapangan satu armada per bentuk muatan (A19); truk ditunda ke Tahap 8 (jarak dermaga–lapangan = panjang trestle; rumus truk Excel memakai satuan keliru — produktivitas box/jam ÷ 60 dianggap menit). Kekeliruan Excel tanpa dampak angka K15 (tidak diberi ID): luas petikemas kosong = salinan luas full (`F29:F32`, porsi kosong `F37` tidak dipakai; K15 = 100 %), `F48` memakai dwell outbound untuk kosong inbound tahun ke-1 (muatan 0), `F233` memakai kapasitas tangki RBD untuk CPO (sama 20.000 m³). Validasi: tiruan Excel `excel_storage` = golden `Fasilitas Daratan` (dwell, luas CY, ground slot, RTG full/kosong per flow, silo, gudang, tangki, forklift, dozer; 20 th) dan tiruan + koreksi (A12, A13, A18, A19, A20) = engine untuk setiap variabel & kunci; hitungan tangan stok = satu pengapalan; forklift & dozer = Excel persis. Investasi penyimpanan (termasuk temuan baris `Investasi!N78` yang memakai penambahan, bukan total luas gudang) = Tahap 8.

### 5.7 Fasilitas perairan & trestle vs keruk — sheet `Fasilitas Perairan`, `Trestle`
**Kapal penentu (governing vessel)** = per terminal per tahun: LOA, B, dan T **masing-masing** maksimum kumulatif kapal rencana flow aktif (F > 0) di terminal itu; kunci `site` = semua terminal, dipakai alur & kolam putar (A21).

| Variabel | Rumus |
|---|---|
| kedalaman perlu `D[τ]` | aturan `waterside.depth_rule`: `factor` → `faktor · T[τ]` (K15: 1,5 T, `depth_factor_of_draft`); `margin` → `T[τ] + margin` (`depth_margin_m`, bawaan 1 m; tabel Wa alur memakai h/T = (T + m)/T). Batas kedalaman KEK di kelayakan §5.2 memakai aturan yang sama |
| lebar alur | 1 jalur `Wm + ΣWa + 2Wb`; 2 jalur `2(Wm + ΣWa) + 2Wb + Ws`, kelipatan B kapal penentu tapak. Tabel PIANC (`Fasilitas Perairan!B11:G84`, konstanta engine): Wm dari kemampuan manuver; Wa dari kelas kecepatan, angin, arus melintang & memanjang, gelombang, SBNP, dasar laut dan kedalaman (keduanya 0 bila h ≥ 1,5 T); Wb dari kemiringan alur; Ws dari kecepatan (A22) |
| panjang alur | alur panjang 2L (frekuensi tinggi) / 1,5L; pendek 1,5L / L |
| pintu masuk, jarak henti, kolam putar, radius labuh | `1 LOA`, `7 LOA`, diameter `2 LOA` dengan kapal tunda / `4 LOA` tanpa, luas `π(D/2)²` (A23), `L + 6D` |
| `x*[τ]` | jarak pertama dari pantai dengan batimetri ≥ `D[τ]` (interpolasi linier); tidak tercapai → peringatan, opsi trestle & campuran tidak layak |
| kolam tambat | panjang per tambatan: dermaga menerus = panjang unit, jetty = `1,175 LOA`; lebar `1,5 B` kapal penentu terminal (A24) |
| opsi **trestle** | trestle `x*`, tanpa keruk |
| opsi **trestle + keruk** (`mixed`) | trestle `min(L_opsi, x*)` (`trestle_dredge.trestle_length_m`) atau `θ · x*` bila `plans[].trestle_fraction` diisi; keruk kolam tambat `nBerth · panjang · lebar · (D − kedalaman di ujung trestle)` |
| opsi **keruk** (`dredge`) | tambatan di garis pantai (trestle 0), keruk kolam tambat dari kedalaman batimetri di 0 m |
| biaya dasar | `panjang trestle · lebar trestle terminal · Rp/m² + volume keruk · Rp/m³`, harga tahun dasar (eskalasi & jadwal bangun di §5.8); trestle > `max_length_m` → opsi tidak layak |

**Implementasi Tahap 8a (2026-11-24)** — `calc/waterside.py` (tabel PIANC & fungsi per baris) + `run.waterside_chain`, `run.truck_chain`; modul API `waterside` (menarik `demand`, `voyage`, `terminal`): 18 variabel `waterside.*` berkunci terminal (`MP`, `CC`) atau `site`, plus `storage.trucks` berkunci id alat transport (butuh panjang trestle). Respons menambah `waterside_options` (ketiga opsi: panjang trestle, θ, kedalaman ujung, luas trestle, volume keruk, biaya per terminal & total, layak/alasan, `selected`), `governing_ships` (terminal | site → loa/beam/draft → id kapal akhir horizon) dan `channel_parts` (komponen lebar alur).
- **Keputusan pengguna (2026-11-24):** kapal penentu per terminal per tahun mengikuti rencana kapal (A21); keruk hanya kolam tambat seperti Excel — alur & kolam putar dicatat sebagai dimensi tanpa biaya; truk = truk per alat × alat B/M aktif (A25); alokasi biaya bersama berbasis pemakaian (§13 no. 9, diterapkan Tahap 8c).
- **Semantik desain:** perairan dirancang untuk kebutuhan **akhir horizon** dan ada sejak tahun pertama terminal punya tambatan; seri `trestle_len`, `tip_depth`, `pocket_*` konstan sejak tahun itu, `dredge_vol` dan `cost` mengikuti jumlah tambatan tahun itu (keadaan terpasang, bukan penambahan — penambahan & jadwal di 8b). Variabel `waterside.*` mengikuti opsi rencana `plans[].waterside_mode`; engine tidak memilih otomatis — UI menandai opsi termurah, pemilihan otomatis = `dv.waterside` di optimizer (Tahap 9).
- **Kasus:** input baru `terminals[].trestle_width_m`, `trestle.unit_price_key`, `trestle_dredge.unit_price_key`, `waterside.ship_speed_class`; `trestle.max_length_m` jadi opsional; dihapus `trestle.width_mp_m/width_jetty_m`, `trestle_dredge.trestle_width_m/existing_depth_m`. Truk diekstrak ulang dari `Fasilitas Daratan` (tambah truk GC).
- **Validasi:** tiruan Excel `excel_waterside` = golden 49 sel `Fasilitas Perairan`/`Trestle` (termasuk volume keruk per fase dan biaya opsi terpilih `Model!K395` Rp 415 M), `excel_trucks` = golden truk `Fasilitas Daratan!F118:F217`; tiruan + koreksi A21–A25 (di atas koreksi flow & terminal) = engine untuk setiap variabel, kunci, opsi, dan truk. Hitungan tangan: x* CC = 541,4 m, lebar alur 9,4 B = 402,3 m, kolam putar π · 255², volume keruk opsi campuran. I8 didemokan di test (batimetri lebih dalam → lebih murah; kedalaman tak tercapai → trestle tidak layak; panjang maks). K15 terkoreksi (opsi rencana trestle penuh): trestle penuh Rp 416,2 M, trestle + keruk Rp 339,0 M, keruk penuh Rp 245,2 M (tiruan Excel: 415 / 602,3 / 192,8 M); truk PK 33 → 132, GC 24, CK 24 sejak th-8 (Excel 6 / 6 / 0 tetap 20 th). Laporan: `tools/diff_k15.py` bagian perairan & truk.

### 5.8 Investasi & staging — sheet `Investasi`, `Model` 361–400
Investasi = **penambahan kapasitas terpasang × harga satuan × faktor eskalasi**, dicatat di **tahun bangun**. Kebutuhan terpasang per tahun datang dari modul hulu (tidak pernah turun): `terminal.n_berth`, `terminal.n_equipment`, total `storage.cy / gc / silos / tanks`, `storage.yard_equipment`, `storage.trucks`, `storage.pipeline`.

| Pola (`plans[].staging`) | Aturan (lead = `construction_lead_years`) |
|---|---|
| `phase` (default, seperti Excel) | tiap tahap `horizon.phases` (s, e) dibangun di th `s − lead` sebanyak `maks(need[s..e]) − terpasang`; lookahead tidak dipakai |
| `incremental` | bila `need[t] > terpasang`, dibangun di th `t − lead` sampai `maks(need[t .. t+N−1])`; N = `berth_lookahead_years` (tambatan, alat B/M, perairan) atau `storage_lookahead_years` (penyimpanan, alat lapangan, truk, pipa) |

| Variabel (`invest.*`, seri per tahun bangun) | Kunci · kuantitas × harga |
|---|---|
| `invest.berth` | terminal · tambatan ditambah × basis harga `berth_price_key` (m / m² / unit, §4.5) |
| `invest.handling` | id alat B/M · alat ditambah × `price_usd` × kurs (e alat) |
| `invest.waterside` | terminal · trestle opsi rencana dibangun **penuh** (desain akhir horizon) bersama tambatan pertama terminal; keruk kolam tambat per tambatan ditambah = `Δtambatan · volume keruk desain / tambatan akhir`, langsung ke kedalaman desain akhir |
| `invest.storage` | `cy`, `gc` (m²), `bulk` (silo), `liquid` (tangki) · penambahan × `unit_price_key` fasilitas |
| `invest.pipeline` | flow curah cair · Δ panjang pipa × `pipe_price_key` |
| `invest.yard_equipment` | id alat lapangan & truk · Δ unit × `unit_price_key` (e alat) |
| `invest.total` | `total` · Σ semua item per tahun bangun |

- **Eskalasi** (A27): faktor `(1 + e)^t` bila `params.apply_escalation`, t = tahun bangun, th 0 = tahun harga satuan; e infra untuk tambatan, perairan, penyimpanan & pipa, e alat untuk alat B/M, alat lapangan & truk. Default mati (K15 = Excel).
- **Seri & PV:** indeks 0 = th `1 − lead` (K15: th 0; respons `invest_start_year`), panjang `T + lead`. Tiap `waterside_options[]` dilengkapi `build_year` (trestle per terminal), `invest_total` (terjadwal) dan `pv = Σ I[t] / (1 + r)^t` ke th 0 dengan `discount_rate` (I9); UI menandai opsi termurah menurut PV.
- **Implementasi Tahap 8b (2026-11-27)** — `calc/invest.py` (`schedule`, `escalation`, `costed`, `price_basis`, `berth_quantity`, `pipe_length`, `present_value`) + `run.pipeline_chain`, `run.invest_chain`; modul API `invest` (menarik `demand`, `voyage`, `terminal`, `storage`, `waterside`); `storage.pipeline` ikut modul `waterside` (butuh trestle desain). Keputusan pengguna (2026-11-27): kedua pola bangun, default per tahap; keruk ikut tambatan sampai kedalaman akhir, trestle penuh bersama tambatan pertama; tahun bangun = tahun pakai − masa konstruksi untuk semua komponen; eskalasi = opsi, default mati (saklar layar 1 & 9); batas kedalaman opsional; harga per fasilitas bisa diganti (silo bawaan harga tangki seperti Excel); GC = harga lapangan GC, truk curah & GC = headtruck.
- **Validasi:** tiruan Excel `excel_invest` = golden `Model!K369:AF395` (22 kolom th −1..20: alat lapangan, pipa, alat B/M, penyimpanan, dermaga MP, jetty CC, trestle) beserta luas GC `Investasi!N78` dan panjang pipa; tiruan + koreksi A26, A28, A29, A30 (di atas koreksi hulu) = engine untuk setiap variabel & kunci, dan PV opsi perairan. Hitungan tangan: tambatan MP ke-3 dipakai th-14 → dibangun th 10 (per tahap) / th 13 (saat dibutuhkan); lookahead & masa konstruksi; eskalasi; diskonto I9; truk & pipa; batas kedalaman. K15 terkoreksi Σ investasi nominal **Rp 3.540,5 M** (tiruan Excel Rp 3.238,2 M): RTG 1.316 → 1.596 M dan CY 1.224,8 → 934,5 M (hulu A18/A19), GC 4,5 → 55,0 M (A28), pipa 4,6 → 7,5 M (A30), dermaga MP th −1 → th 0 (A26), trestle Rp 415 M di th −1 → MP th 0 + CC th 10 (A29), truk baru PK 158,4 / CK 28,8 / GC 28,8 M (A25). PV opsi: trestle penuh Rp 406,3 M, trestle + keruk 281,3 M, keruk penuh 146,8 M. Laporan: `tools/diff_k15.py` bagian investasi.

Tahap 8 dipecah (2026-11-24): **8a** perairan (§5.7), **8b** investasi & staging (bagian ini, selesai 2026-11-27), **8c** agregasi & objektif (§5.9, layar 9, selesai 2026-11-27). Seri `invest.total` = arus kas nominal (metrik laporan); total cost memakai beban modal `agg.capital` (§5.9).

### 5.9 Agregasi & objektif — sheet `Model` 398–409
Excel K15: `K399:AF399` TC th −1..20 = baris investasi (tanpa `K384` tangki CC, A32) + shipping cost 338–347; `K400` = (TC[−1] + TC[0]) / 20 tanpa bunga, ditambahkan ke TC th 1..20 (`K403`), tahap th 5/10 nominal di tahun bangun; `K404` = K403 / muatan setara ton (`N13` = `AN89`, TEU × ton/TEU, A7); `K405` = UC / (1 + J403)^t; `K407` = PMT(J403, 20, Σ K405); `K408` = Σ K403 nominal tanpa diskonto (tidak ada NPV, A31); `K409` = K407 × muatan setara ton (A33). Sheet `Rangkuman` tidak merujuk baris ini (blok investasinya rusak, A34).

| Variabel | Kunci · rumus v2 |
|---|---|
| `agg.capital` beban modal | kategori (`berth`, `handling`, `waterside`, `storage`, `pipeline`, `yard_equipment`) + `total` · `Σ_b I_b · (1 + r)^(L − 1) · CRF(r, n)` untuk `b + L ≤ t`; I_b = investasi nominal tahun bangun (§5.8), L = masa konstruksi, n = `params.economic_life` per kategori (truk: `trucks`) |
| `agg.om` O&M | kategori + `total` · porsi `om_rate_infra` (dermaga, perairan, penyimpanan, pipa) / `om_rate_equipment` (alat B/M, lapangan, truk) × Σ investasi yang sudah dipakai |
| `agg.shared` biaya bersama teralokasi | flow · Σ grup (beban modal + O&M) · u · w_f / Σ w |
| `agg.idle` kapasitas menganggur | grup + `total` · Σ grup (beban modal + O&M) · (1 − u) — metrik |
| `agg.flow_cost` | flow · shipping cost + `agg.shared` |
| `TC[t]` = `agg.tc` | `total` · Σ shipping cost + `agg.capital` + `agg.om` (= Σ biaya flow + menganggur) |
| **NPV total cost** = `obj.npv` | `Σ_t TC[t] / (1 + r)^t`, t = 1..T, ke th 0 → **objektif default v2** |
| `UC[t]` = `agg.uc` | flow (satuan flow) + `ton` + `TEU` · biaya / muatan; kelompok = Σ biaya flow bersatuan itu / Σ muatannya (A7) |
| `PV_UC[t]`, anuitas | `UC[t] / (1+r)^t`, `PMT(r, T, Σ PV_UC)` per flow & kelompok — metrik cara K15 |
| `agg.lcu` levelized unit cost | flow + kelompok · `Σ PV(biaya) / Σ PV(muatan)` — metrik (A33) |

Grup pemakaian (u = porsi terpakai = min(1, kebutuhan / kapasitas terpasang); kapasitas terpasang = Σ penambahan §5.8 yang sudah dipakai, b + L ≤ t):

| Grup | Item investasi | Bobot w_f | Kebutuhan / kapasitas |
|---|---|---|---|
| terminal (MP, CC) | tambatan, alat B/M, trestle & keruk | berth-days flow | Σ berth-days / (hari kerja · BOR maks) vs tambatan terpasang |
| fasilitas (`cy`, `gc`, `bulk`, `liquid`) | penyimpanan | arus Q flow (`storage.throughput`) | Σ kebutuhan per flow (m², silo, tangki) vs terpasang |
| alat lapangan & truk (per id) | `invest.yard_equipment` | Q flow bentuk muatannya | kebutuhan unit vs terpasang |
| pipa (per flow CC) | `invest.pipeline` | flow itu sendiri | panjang perlu vs terpasang |

- **Keputusan pengguna (2026-11-27):** investasi masuk TC sebagai **anuitas modal** sejak tahun pakai (bunga masa konstruksi dikapitalisasi; aset berumur < horizon dianggap diganti dengan biaya sama, beban berlanjut); **umur ekonomis per kategori** (bawaan dermaga & jetty, trestle & keruk 50 th; penyimpanan & pipa 30; alat B/M 20; alat lapangan 15; truk 10; bisa diedit); **nilai sisa implisit** (beban setelah horizon tidak dihitung); **O&M** = parameter % investasi terpasang per tahun, bawaan 0 seperti Excel; **diskonto ke th 0** (sama dengan PV opsi perairan §5.8 dan Excel K405); **kapasitas menganggur dipisah** (flow hanya menanggung porsi terpakai; sisanya tetap di TC & NPV, tidak masuk UC); unit cost **per flow + Rp/ton & Rp/TEU**; metrik **anuitas cara K15 + levelized**; objektif bawaan tetap NPV total cost (§13 no. 2).
- **Implementasi Tahap 8c (2026-11-27)** — `calc/agg.py` (`crf`, `capital_charge`, `om_cost`, `installed`, `shares`, `unit_cost`, `discounted`, `npv`, `annuity`, `levelized`, `Asset`) + `run.agg_chain`; `run.invest_chain` mengembalikan `InvestPlan` (nilai, tahun indeks 0, item investasi + grup, penambahan kapasitas per grup); modul API `agg` (menarik semua modul). Kasus: `params.economic_life`, `om_rate_infra`, `om_rate_equipment`. Registry 210 variabel (+ `agg.capital`, `agg.om`, `agg.shared`, `agg.idle`, `agg.flow_cost`, `agg.lcu`, 3 input; `invest.total` & `agg.idle` = metrik).
- **Validasi:** tiruan Excel `excel_agg` = golden `Model!K399:AF399` (th −1..20), `K400`, `K403:AD403`, `N13:AG13`, `K404:AD405`, `K406`, `K407`, `K408`, `K409:AD409`, `AE409` (toleransi 1e-6 seperti rantai per flow); tiruan + koreksi A32, A31, A7 (di atas koreksi hulu & investasi) = engine untuk setiap variabel `agg.*`/`obj.npv` dan kunci. Hitungan tangan: beban modal dermaga MP 7,5 M · CRF(10 %, 50) sejak th 1, masa konstruksi 2 th, PV beban = PV investasi bila umur pas habis di akhir horizon, identitas Σ biaya flow + menganggur = TC, porsi terminal MP = berth-days / (tambatan × 365 × BOR maks), anuitas & levelized, I9 (12 % → NPV turun), O&M & umur. K15 terkoreksi: **NPV TC Rp 105,2 T** (Excel tanpa NPV; K403 didiskon = Rp 84,4 T), Σ TC 20 th Rp 319,8 T nominal (Excel K408 Rp 256,4 T); beban modal Σ Rp 7,13 T, kapasitas menganggur Rp 1,14 T; anuitas **Rp 280 rb/t** & **Rp 1,82 jt/TEU** (levelized Rp 303 rb/t & 1,81 jt/TEU) vs Excel Rp 550.785/t setara ton. Laporan: `tools/diff_k15.py` bagian agregasi.

---

### 5.10 Inti voyage — satu kapal × satu rute × satu muatan (Tahap 14c)
Lapisan `engine/src/tpt_engine/calc/core.py` menghitung §5.1 (bagian bergantung kapal), §5.2–5.3 dan §5.4 untuk **satu voyage tanpa `Case` utuh** (tanpa KEK/terminal/rencana/fase). **Satu sumber rumus:** `run._demand_side`, `run.voyage_chain`, `run.cost_chain` (dipakai `/calculate`, `/compare`, prakalkulasi optimizer) hanya membentuk `VoyageSpec` dari kasus (`run.voyage_spec`) lalu memanggil `core.demand_side`, `core.voyage_values`, `core.cost_values`; kelayakan kasus (`vessel.feasibility`) memanggil `vessel.check` yang sama, pelabuhan asal/tujuan `voyage.port_of_route`, kedalaman perlu `waterside.depth_required` (aturan `DepthRule`: kondisi perairan kasus atau ujung terminal voyage). Tidak ada rumus baru dan tidak ada temuan audit baru.
- **Input `VoyageSpec`:** `ship`, `ship_type` (regresi TCH), `commodity`, `cargo_form`, `direction` (inbound = bongkar di terminal sendiri), `unit` (satuan volume), `ship_unit` (TEU untuk petikemas), `demand` (seri per tahun, satuan volume), `route` (leg; ujung terminal sendiri = `KEK`) + `ports` (pelabuhan eksternal), `home` (`HomeEnd`: alat B/M, alat per tambatan — Vesper: dari rentang LOA, A10 —, kelas tarif jasa kepelabuhanan atau kosong = TERSUS, jenis tambatan, batas & aturan kedalaman), `params`, `tariffs`, `allowed_ship_types` (kosong = tidak dicek), `label` (awalan pesan; Vesper: id flow).
- **Hasil `VoyageResult`:** `values` berkunci id registry (sama dengan baris `/compare` + `vessel.teu_cap`), `feasible`/`reasons`/`notes`, `port_breakdown` (komponen per call), `warnings`. Galat data (params/tarif/tipe kapal/alat kosong, pelabuhan rute tidak ada, RTD > hari operasi, tonPerTEU = 0) → `VoyageError`/`CostError` berawalan `label`.
- **API:** `POST /api/voyage` `{voyage: VoyageSpec, base_case?}` → `VoyageResult`; `base_case` (id file `cases/`) melengkapi `params`, `tariffs`, `ship_type` (dari kode tipe kapal) dan `allowed_ship_types` (matriks kompatibilitas) yang kosong; galat → 422, kasus tak dikenal → 404. Fondasi aplikasi turunan (mis. freight calculator satu voyage) dan agenda modul AI (§12).
- **Bukti (DoD):** inti voyage = rantai Vesper untuk setiap flow × setiap kapal kompatibel (alat rencana) K15/K21/K24, lewat JSON tervalidasi (nilai, kelayakan, galat, rincian biaya pelabuhan); hasil `/calculate`, `/compare` semua flow dan kandidat optimizer ketiga kasus identik byte-per-byte sebelum/sesudah refactor (`engine/tests/test_voyage_core.py`).

## 6. Model optimasi

### 6.1 Formulasi
**Sets:** F flow, K kapal, E alat, T tahun, τ terminal, M mode pengembangan (trestle/keruk/campuran).

**Variabel keputusan**
| Var | Domain | Arti |
|---|---|---|
| `y[f,k]` | {0,1} | kapal k melayani flow f |
| `z[τ,e]` | {0,1} | alat e dipakai di terminal τ |
| `w[m]` | {0,1} (atau θ ∈ [0,1]) | mode pengembangan perairan |
| `nBerth[τ,t]`, `nAlat[τ,t]` | integer | turunan, bisa dijadikan variabel |
| *(opsional)* `s[f,v]` | {0,1} | level kecepatan (slow steaming, catatan K21 "Vs dikurangi biar BBM murah") |
| *(nanti)* armada campuran | integer | >1 tipe kapal per flow |

**Batasan inti:** `Σ_k y[f,k] = 1` · `y[f,k] = 0` jika tidak feasible · `Σ_e z[τ,e] = 1` · alat kompatibel dengan semua bentuk muatan di τ · kedalaman perlu ≥ `T_k·(1+c)·y[f,k]` · BOR ≤ BOR_max (lewat `nBerth` integer) · jangkauan alat ≥ kebutuhan · *(opsional)* interval layanan ≤ lama konsumsi / kapasitas penyimpanan.

**Objektif:** **min NPV total cost** (`obj.npv`). Unit cost (Rp/ton, Rp/TEU, levelized, anuitas) tetap **metrik** hasil; objektif unit cost ditunda (keputusan Tahap 9a, 2026-11-28). Alasan: demand per flow tidak bergantung keputusan, sehingga min levelized unit cost dengan TC penuh ≡ min NPV; versi yang hanya memakai biaya teralokasi (tanpa kapasitas menganggur) justru membuat kapasitas berlebih tampak gratis.

**Ruang keputusan (keputusan Tahap 9a):** `y[f,k]` kapal per flow (hanya kapal **feasible**, bukan sekadar compatible), `z[τ,e]` alat per terminal, `w[m]` mode perairan (trestle / campuran / keruk; θ dari plan). Kecepatan = Vs (`s[f,v]` belum dipakai; slot `[v]` disiapkan di koefisien), pola staging dari plan acuan (K15 `phase`). Satu kapal per flow untuk 20 th (default, seperti Excel/Evolver); **opsi ganti kapal per fase** horizon (Tahap 9b, §6.4: `plans[].ship_by_flow_phase`, `calculate()` menyambung seri per tahun). Kombinasi gagal (kapal gugur kelayakan, D_TEU tak terhitung, `VoyageError`, `CostError`, mode perairan tidak layak) dibuang dengan alasan dicatat. Level kedalaman diskret = kedalaman perlu (aturan §5.7) untuk setiap T_k distinct kapal kandidat per terminal.

**Kopling antar flow (telusur engine Tahap 9a):**

| Suku | Terpisah per | Rumus / sumber | Terkopel lewat |
|---|---|---|---|
| shipping cost → `opt.pv_ship` | (f, k, e_τ) | §5.3–5.4 (alat menentukan tPortKEK → RTD → N_ship) | — (separabel) |
| ship-days, berth-days | (f, k, e_τ) | `F · (tPortKEK + IT)`, `⌈· LOA/L_unit⌉` / jetty `⌈·⌉` | tambatan τ |
| lama konsumsi, kebutuhan penyimpanan per flow, Q | (f, k) | §5.6 (luas/silo/tangki per flow, satu muatan per call) | total fasilitas |
| nEq per tambatan | k | tabel rentang LOA (A10) | alat τ |
| `nBerth[τ,t]` | terminal | `⌈Σ_f berth-days / (BOR_max · WD)⌉`, tidak pernah turun | Σ flow τ |
| `nAlat[τ,t]` | terminal | `nBerth · maks nEq kapal aktif` (kumulatif) | maks flow τ |
| kapal penentu → kedalaman → trestle / keruk | terminal (site: dimensi tanpa biaya) | maks LOA/B/T kumulatif → `D` → x*, panjang trestle opsi mode, keruk `nBerth · L_kolam · 1,5B · (D − kedalaman ujung)` | maks flow τ + mode (global) |
| truk dermaga–lapangan | alat transport (bentuk muatan → τ) | maks truk/alat × `min(nAlat, nEq_maks · ⌈Σ shipDays / WD⌉)`, jarak = trestle | alat, trestle, Σ flow bentuk |
| pipa curah cair | flow CC | trestle τ + LOA_k · nBerth[τ] | trestle, tambatan τ |
| total penyimpanan, alat lapangan | fasilitas / bentuk muatan | Σ flow, tidak pernah turun; alat `⌈Σ Q / kapasitas⌉` | Σ flow fasilitas |
| investasi (staging) | item × tahun bangun | per tahap: `maks(need[tahap]) − terpasang`; lookahead (incremental) | seluruh seri kebutuhan |
| beban modal + O&M → NPV | item × tahun bangun | linear: `I_b · (κ_modal[umur, b] + κ_O&M[b])` | — (linear) |
| kapasitas menganggur | grup | ikut TC & NPV (bukan alokasi) — membangun lebih awal = biaya | — |

Antar terminal hanya terkopel lewat **mode perairan** (satu per plan) dan fasilitas/alat lapangan bersama (bentuk muatan dilayani satu terminal; K15: fasilitas tidak dibagi) → **komponen** terminal; untuk mode tetap, NPV terpisah per komponen (K15: {MP}, {CC}).

**Ukuran ruang K15:** kapal feasible per flow 5–14 (in.damai 7, out.damai 7, in.fantasi 14, out.fantasi 12, in.esa 8, out.esa 9, in.baru 7, out.baru 12, in.adi 5, out.adi 8; 21 kapal compatible gugur), alat MP 6, CC 5, mode 3 → **521 kandidat** (f, k, e); level kedalaman MP 27, CC 8. Enumerasi penuh 1,79·10¹¹ (2,0·10⁹ kombinasi kapal × 30 alat × 3 mode); per terminal MP 2,99·10⁸ × 3 mode, CC 200 × 3 mode.

### 6.2 Strategi penyelesaian
Kopling antar flow hanya lewat (a) alat B/M di terminal (mempengaruhi port time semua flow di τ), (b) kapal penentu (kedalaman → biaya trestle/keruk), (c) jumlah tambatan bersama. Maka:

1. **Engine memprakalkulasi** koefisien biaya & berth-days untuk setiap kombinasi `(f, k, e_τ(f), [v])` — semua nonlinearitas (ROUNDUP, lookup, TCH) selesai di sini.
2. **MILP (HiGHS via `highspy`)** memilih kombinasi dengan variabel biner `x[f,k,e]`, level kedalaman diskret (big-M), dan `nBerth` integer. Ukuran K15: ~10 flow × ≤15 kapal × 10 alat → ribuan biner, kecil untuk HiGHS.
3. **Enumerasi pembanding** (outer: mode × alat × level draft; inner: kapal per flow — penuh atau branch & bound eksak; argmin per flow hanya incumbent awal karena suku terkopel bergantung gabungan kapal, §6.3) untuk validasi & penjelasan.
4. **Bukti konvergensi:** callback HiGHS merekam `(waktu, incumbent, dual bound, gap)` setiap kali solusi membaik / log MIP; layar 10 menggambar incumbent (turun) dan batas bawah (naik) terhadap waktu sampai gap 0 % (pengganti grafik iterasi Evolver; keputusan Milestone A 2026-11-22).
5. **Penjelasan:** untuk tiap flow tampilkan 3 kandidat terbaik + selisih biaya + batasan yang aktif ("kapal X lebih murah tapi draft 12,9 m > 11,5 m Badas").

Ini menggantikan Solver/Evolver (GA) di Excel yang tidak menjamin optimum global.

Tahap 9 dipecah (2026-11-28): **9a** prakalkulasi koefisien, evaluator terdekomposisi, enumerasi pembanding (§6.3, selesai 2026-11-28); **9b** MILP HiGHS + endpoint `/optimize` + opsi ganti kapal per fase (§6.4, selesai 2026-11-28); **9c** penjelasan (top-3 per flow, batasan aktif) + layar 10 (§6.5, selesai 2026-11-28).

### 6.3 Prakalkulasi, evaluator & enumerasi (Tahap 9a)
**Implementasi (2026-11-28)** — paket `engine/src/tpt_engine/optimizer/`:
- `candidates.py` — `build_candidates(case, plan_id, ships=, equipment=)` → `CandidateSet`: untuk setiap flow × kapal **feasible** × alat terminal flow, rantai §5.1–5.4 + bagian per flow §5.5–5.6 dengan fungsi `calc.run` yang sama dengan `calculate()` (`_demand_side`, `voyage_chain`, `cost_chain`, `terminal_chain`, `storage_chain`) — bukan `compare()`. `opt.pv_ship` = PV biaya pelayaran kandidat. Kombinasi gagal → `excluded` + alasan. `depth_levels` = `opt.depth_level`. K15: 521 kandidat, 21 dibuang (semua gugur kelayakan pelabuhan eksternal: draft / dermaga 0,85 LOA), **prakalkulasi 0,15 s**.
- `evaluate.py` — `evaluate(cs, Selection)` = **NPV terdekomposisi** `Σ_f opt.pv_ship + Σ_komponen Σ_item Σ_b I_b · (κ_modal + κ_O&M)`, dengan suku terkopel per komponen terminal (`evaluate_component`) dihitung oleh `calc.run` (terminal, storage, waterside, truk, pipa, invest) atas kandidat terpilih; `opt.capital_coef` κ_modal = `(1+r)^(L−1) · CRF(r, umur) · Σ_{t=b+L}^{T} (1+r)^−t`, `opt.om_coef` κ_O&M = `porsi · Σ_{t=b+L}^{T} (1+r)^−t` (bentuk linear untuk MILP 9b). Mode perairan tidak layak di terminal komponen (x* tak tercapai, trestle > panjang maks) → pilihan tidak layak. Mengembalikan juga TC, beban modal & O&M per kategori (cek terhadap `calculate`). ±3 ms per evaluasi K15.
- `enumerate.py` — `optimize(cs, method="bnb"|"full")`: luar = mode × alat per terminal komponen × level kedalaman (partisi tepat: kapal penentu terminal tepat di level itu); dalam = penelusuran kapal per flow. `full` = semua kombinasi (instance kecil). `bnb` = branch & bound **eksak** dengan batas bawah `suku terkopel(flow terpilih) + Σ min opt.pv_ship flow sisa`, sah karena suku terkopel tidak turun bila flow ditambahkan (dites properti) — syarat staging `phase` dan κ · eskalasi tidak naik terhadap tahun bangun (`bnb_valid`; selain itu turun ke `full`, karena lookahead `incremental` bisa membuat kebutuhan lebih besar dibangun lebih lambat). Incumbent awal: argmin `opt.pv_ship` per flow dan plan acuan, diperbaiki penurunan koordinat. Argmin per flow saja tidak optimum karena tambatan, penyimpanan, dan kapal penentu bergantung pada gabungan kapal. `subcase(case, flows)` membuat instance kecil. Optimum kasus = `min_mode Σ_komponen optimum komponen`.
- Registry 219 variabel: + `opt.candidate`, `opt.pv_ship`, `opt.depth_level`, `opt.capital_coef`, `opt.om_coef`, `opt.npv` (turunan), `opt.enum` (metrik), input `in.site.depth_rule`, `in.site.depth_margin`; `impl` optimizer = `"optimizer.<modul>:fungsi"`. Laporan: `tools/opt_k15.py`.
- **Validasi** (`tests/test_optimizer.py`): evaluator = `calculate(..., ["agg"])` persis (NPV, TC, beban modal & O&M per kategori, rel 1e-12) untuk k15-excel dan 24 pilihan acak feasible (seed tetap, ketiga mode); koefisien kandidat = nilai `calculate()`; κ = `agg.npv(agg.capital_charge)`; kombinasi gugur & mode tidak layak ditolak dengan alasan; monotonisitas suku terkopel (batas bawah); instance kecil (in/out.damai + in/out.adi, ≤ 3 kapal, 2 alat per terminal, 648 kombinasi) — `full` dan `bnb` = brute force `calculate()`, per mode juga.
- **Hasil K15:** NPV Evolver (k15-excel, trestle penuh) **Rp 105,179 T**; optimum terbukti (bnb, 3.090 simpul, ±7 s) **Rp 102,628 T (−2,43 %)** dengan mode keruk, alat MP LHM 800 & CC Emco Wheaton B0030-16, kapal berubah in.fantasi ALS CERES → INTEGRA, out.esa AETOS → PACIFIC SPIKE, out.adi THEA → SUNDA (kedalaman desain MP 19,32 m, CC 20,70 m); optimum per mode: trestle 102,962 T, campuran 102,819 T, keruk 102,628 T; `calculate()` atas pilihan itu = angka yang sama.

### 6.4 MILP HiGHS, kapal per fase & `/api/optimize` (Tahap 9b)
**Formulasi final** (`optimizer/milp.py`, objektif dalam Rp miliar di solver). Indeks: flow f, kandidat c = (kapal, alat) dari `CandidateSet`, tahun y, tahap p (`horizon.phases`, tahun bangun b_p = awal − masa konstruksi, akhir e_p), grup kapal g (satu untuk 20 th, atau = tahap bila kapal per fase), terminal τ, mode m, level kedalaman ℓ.

| Suku | Variabel & batasan | Status |
|---|---|---|
| pilihan | `x[f,g,c]` biner, Σ_c x = 1; `z[τ,e]` biner, Σ = 1, x ≤ z[τ, alat c]; `w[m]` biner, Σ = 1 | eksak |
| biaya pelayaran | Σ PV(shipcost kandidat, tahun grup g) · x | eksak, linear |
| tambatan | `N[τ,y]` bulat: BOR·WD·N ≥ Σ berth-days · x, N[y] ≥ N[y−1]; kapasitas tahap = N[e_p] | eksak (⌈⌉ & tidak turun = nilai minimal saat minimisasi) |
| alat B/M | μ[τ,y,q] = [maks nEq kapal aktif s.d. y ≥ q] (naik di y, turun di q; x_c ≤ μ[tahun aktif pertama grup, q(c)]); A[τ,y] = Σ_q Δq · πA, πA ≥ N − Ū(1 − μ); H[τ,p,e] ≥ A[τ,e_p] − Ā(1 − z_e) × harga alat e | eksak (big-M) |
| level kedalaman | `λ[τ,m,ℓ]` biner, Σ_ℓ λ = w_m; ζ_ℓ = Σ_{m, ℓ'≥ℓ} λ; x_c ≤ ζ[level(c)]; Σ_m λ[ℓ] ≤ Σ x kapal tepat di ℓ → λ = level kapal terdalam terpilih; (m, ℓ) tidak layak (x* tak tercapai, trestle > panjang maks) = 0 | eksak untuk biaya apa pun (tidak butuh monoton) |
| trestle | Σ λ · luas(m, ℓ) · Rp/m² · κ(tahun tambatan pertama — tetap, tidak bergantung kapal) | eksak, linear |
| keruk | p_dr · L_kolam(maks LOA) · 1,5·maks B · (D_ℓ − kedalaman ujung) · K, K = Σ_p ΔN[e_p] · κ_p: indikator kenaikan level LOA u_i & B v_j (x_c ≤ u[i(c)]), ψ ≥ K − K̄(3 − λ − u − v) dengan koefisien Δa_i · Δb_j · g_mℓ (dermaga menerus: panjang kolam tetap → tanpa u) | eksak (big-M) |
| truk | G[F,y] bulat ≥ Σ shipDays / WD; B = Σ_q Δq · πB (μF per tahun, nEq bentuk F); cr ≥ A − Āδ, cr ≥ B − B̄(1 − δ), δ biner (= min); TR[F,p] ≥ per(e, jarak trestle(m, ℓ), arah aktif) · cr − T̄(2 − z_e − Σ λ grup sama-per) | eksak (big-M) |
| pipa | P[f,p] ≥ trestle(λ) + Σ_c LOA_c · ρ, ρ ≥ N[e_p] − Ū(1 − x) (kapal tetap dalam tahap → maks di akhir tahap) | eksak |
| penyimpanan, alat lapangan | S[fac,p] ≥ Σ kebutuhan per flow · x (tahun di tahap p), S_p ≥ S_{p−1}; alat lapangan bulat ≥ Σ Q / kapasitas | eksak |
| staging & beban modal | penambahan × harga × eskalasi × (κ_modal + κ_O&M) ditelusupkan ke kapasitas tahap: koefisien k_p − k_{p+1} | eksak bila staging `phase` dan k tidak naik terhadap tahun bangun; selain itu **didekati** |

Indikator ATAU ditulis berantai (satu baris pendek per kandidat) — 78 rb nonzero untuk K15 (bentuk awal 129 rb).

**Keputusan pengguna (2026-11-28):** batas bawaan **60 s, gap 0,1 %** (per pemecahan); staging `incremental` atau eskalasi yang melebihi diskonto → **didekati**: MILP memakai staging per tahap, solusi dievaluasi ulang pada staging asli, status `exact = false` dan tidak diklaim optimum; **kapal per fase bebas tanpa biaya ganti** (tiap kapal fase harus feasible); seri → **plan acuan** (solusi dikembalikan ke pilihan plan acuan bila NPV evaluator tidak naik > 1 Rp — ε di objektif tidak bermakna numerik pada skala Rp 10¹⁴); respons **satu solusi + optimum per mode** (top-3 per flow di 9c); metode **milp bawaan, bnb opsi**.

**Kapal per fase:** `plans[].ship_by_flow_phase` (flow → kapal per tahap, menggantikan `ship_by_flow`; validasi jumlah = jumlah tahap); `calculate(…, ship_by_flow_phase)` menghitung rantai §5.1–5.4 per kapal distinct lalu `run.splice` menyambung seri per tahun; nilai skalar per flow yang berbeda antar kapal (payload, nEq, NetMax, ton/TEU…) menjadi seri per tahun; nilai berkunci kapal (V ballast, SFOC, tarif TCH) per kapal; `Chains` = kapal per tahun → berth-days, nEq, kapal penentu kumulatif, truk, pipa per tahun. Override tunggal `ship_by_flow` membuang fase flow itu. `CalcResult.ship_by_flow_phase` menggemakan pilihan. Evaluator (`Selection.ship_by_flow_phase`, `flow_chain`) dan MILP (`x[f,p,c]`) memakai sambungan yang sama.

**API:** `POST /api/optimize` — request = kasus + `options` (method `milp|bnb`, objective `npv`, plan_id, `phased`, `modes`, `fix_ships`, `exclude_ships`, `fix_equipment`, `time_limit`, `mip_gap`, `per_mode`, `tie_break`); respons = plan (kapal per flow [/fase], alat, mode), objektif MILP, batas, gap, status, `exact`, `proven`, NPV evaluator, `npv_calculate`, NPV plan acuan, jejak konvergensi (waktu, incumbent, batas, gap; callback `cbMipImprovingSolution` + `cbMipLogging`), optimum per mode, ukuran model, catatan, dan data penjelasan 9c (koefisien kandidat: PV pelayaran, kedalaman, nEq, terpilih; kandidat dibuang + alasan; level kedalaman; komponen; PV pelayaran per flow; PV bersama per komponen & kategori). Logika di `optimizer/service.py` (`optimize_case`, `calculate_npv`). Web: tombol "Jalankan optimasi" di bar atas memanggil endpoint dan menampilkan status (optimum terbukti / belum / didekati, NPV, selisih vs plan acuan); layar 10 penuh di 9c.

**Validasi** (`tests/test_milp.py`): objektif MILP dengan plan dikunci = evaluator (= calculate) untuk plan acak satu kapal & per fase, ketiga mode; MILP (gap 0) = enumerasi penuh 9a pada 3 instance kecil acak, keseluruhan & per mode; K15 = optimum B&B; jejak (incumbent tidak naik, batas ≤ incumbent, akhir gap 0); kapal per fase: calculate menyambung seri, evaluator = calculate (plan acak), MILP per fase = brute force (in/out.adi, 8² × 3 mode), ≤ satu kapal; staging incremental → didekati + evaluasi ulang = calculate; seri (alat & kapal kembar) → plan acuan; API (milp, bnb, batasan, 422 untuk bnb + per fase).

**Hasil K15** (`tools/opt_k15.py`): MILP gap 0 **Rp 102,628 T** = optimum B&B 9a = calculate (−2,43 % vs Evolver 105,179 T) dalam **±4 s** (bangun model 0,1 s; HiGHS ±2,4 s presolve + 1,5 s solve; 2.814 kolom, 6.563 baris, 795 bulat), B&B 9a ±7 s; per mode (MILP per komponen) trestle 102,962 / campuran 102,819 / keruk 102,628 T, ±2–2,4 s per mode; **kapal per fase Rp 102,510 T (−0,115 % vs satu kapal)**, ±5 s: in.fantasi EVER BLISS → INTEGRA → INTEGRA, out.esa AETOS → PACIFIC SPIKE → AETOS. `/api/optimize` dengan opsi bawaan (termasuk per mode) ±11 s.

### 6.5 Penjelasan & layar 10 (Tahap 9c)
**Keputusan pengguna (2026-11-28):** tiga kandidat terbaik per flow = **optimasi ulang terkunci** — peringkat 1 = solusi; peringkat 2 dan 3 = MILP yang melarang kapal peringkat sebelumnya untuk flow itu (semua fase), sehingga flow lain di komponen terminal yang sama boleh menyesuaikan. Alat dan mode perairan tetap seperti solusi (tafsiran implementasi: penjelasan fokus ke kapal dan komponen lain tidak berubah karena mode tetap → MILP komponen kecil; MILP penuh per alternatif ±4 s × 20 terlalu lambat untuk UI). Δ NPV dievaluasi penuh dengan evaluator (= calculate) dan dipecah: Δ pelayaran flow itu + Δ pelayaran flow lain yang menyesuaikan + Δ investasi bersama per kategori (menjumlah = Δ NPV). **Batasan aktif per flow + per terminal**: per flow, kapal yang PV pelayarannya lebih murah dari pilihan tetapi gugur kelayakan (`Excluded.pv_ship`, rantai yang sama, minimum atas alat) beserta alasannya; per terminal, kapal penentu & level kedalaman (level ke-k dari n), BOR puncak vs maks (tanda bila ≥ 95 % maks), alat per tambatan yang terpotong batas terminal, batas kedalaman tiap mode perairan (x* tak tercapai / trestle > panjang maks), jumlah kombinasi dibuang. **Pakai solusi menimpa plans[0]** (kapal per flow & per fase, alat, mode — tercatat sebagai input berubah; kapal juga di store) dengan tombol **Kembalikan manual**; **optimum per mode hidup bawaan**; objektif unit cost ditampilkan nonaktif dengan alasan §13 no. 2.

**Implementasi (2026-11-28)** — `optimizer/explain.py` (`explain` → `Explanation`: `FlowExplain` dengan `AltOut` peringkat 1–3 dan `cheaper_infeasible`, `TerminalExplain`); `MilpOptions.fix_equipment` & `exclude` (kapal dilarang per flow); `ExplainData.flows/terminals/seconds` di respons `/api/optimize`, opsi `explain` (bawaan hidup). **Tie-break dibatasi ruang yang diizinkan** (mode, alat dikunci, kapal dilarang) — temuan verifikasi layar 10: tanpa batas ini, mode plan acuan yang dilarang pengguna bisa dikembalikan karena lebih murah (test regresi). Registry: `opt.explain`, `opt.active_constraints` (225 variabel).

**Web (layar 10, badge dihitung):** objektif (NPV; unit cost nonaktif + alasan); yang dioptimasi (kapal, alat, mode, kapal per fase; kecepatan & armada campuran nonaktif) — yang tidak dicentang dikunci ke pilihan manual (`fix_ships` / `fix_equipment` / `modes`); batasan: yang selalu aktif (kelayakan pelabuhan, BOR lewat tambatan, kedalaman perlu menurut aturan) sebagai teks berjejak, sakelar mode perairan yang boleh, kunci kapal manual per flow (jangkauan alat & interval layanan belum ada di engine); kotak solver (kandidat, optimum per mode on/off, jalankan, status terbukti/belum/didekati, gap, waktu); grafik konvergensi dari `trace` (domain waktu = rentang titik; titik batas bawah < 97 % objektif dibuang agar skala terbaca); tabel optimum per mode; tabel hasil vs manual (kapal per flow [/fase], alat, mode, berubah/tetap, batasan aktif) + NPV manual → optimum, Δ %; Pakai solusi / Kembalikan manual / ke layar 9; penjelasan per flow (tab flow, tiga kartu dengan Δ NPV & alasan, flow lain yang menyesuaikan, kapal lebih murah tetapi gugur, batasan aktif terminal). Store: `shipByFlowPhase` (dikirim `ship_by_flow_phase`; flow berfase tidak ikut override tunggal), `runOptimize(opsi)` mengirim kasus dengan plans[0] = pilihan manual saat itu (pembanding), `applySolution`, `restoreManual`; layar 2 membaca skalar kapal yang berupa seri per tahun untuk flow berfase. Bar atas: tombol membuka layar 10 dan menjalankan optimasi; status "optimum terbukti · NPV … (Δ % vs manual)".

**Verifikasi browser (api + web):** jalankan (bawaan) → terbukti dalam gap 0,078 %, NPV Rp 102,628 T, total ±17–19 s (MILP ±4 s, per mode ±7 s, penjelasan ±6 s); Pakai solusi → layar 9 NPV Rp 105,18 T → **Rp 102,63 T**; kapal per fase → Rp 102,510 T; keruk dilarang → Trestle + keruk Rp 102,819 T (= optimum mode campuran); Kembalikan manual → Rp 105,18 T; konsol bersih.

---

## 7. Interaksi yang WAJIB terlihat di UI

Ini daftar "cerita" yang harus bisa dialami pengguna — dasar desain layar dan uji penerimaan:

| # | Geser/ubah | Efek berantai yang harus terlihat |
|---|---|---|
| I1 | Kapal lebih besar | payload ↑ → frekuensi ↓ → biaya pelabuhan per tahun ↓ · TCH/hari ↑, BBM/hari ↑ · draft/LOA ↑ → bisa gugur di pelabuhan asal · kedalaman KEK ↑ → trestle/keruk ↑ · LOA ↑ → alat per tambatan ↑ · lama konsumsi ↑ → penyimpanan ↑ |
| I2 | Kecepatan | RTD ↓ → jumlah kapal ↓ · BBM ↑ |
| I3 | Alat B/M lebih produktif | port time ↓ → RTD ↓ & berth-days ↓ → tambatan ↓ · harga alat ↑ |
| I4 | Growth / volume maks / tahun mulai | demand per tahun → kapan tambah kapal, tambatan, alat (staging) |
| I5 | Rasio konversi in→out, ton/TEU | volume outbound & jumlah TEU → frekuensi outbound |
| I6 | BOR maks, hari kerja | jumlah tambatan & panjang dermaga |
| I7 | Harga BBM, kurs, tarif pelabuhan | komposisi biaya & bisa mengubah kapal optimum |
| I8 | Batimetri / clearance | trestle vs keruk berpindah |
| I9 | Discount rate | PV & anuitas, preferensi investasi awal vs bertahap |

Pola UI pendukung: **slider/what-if** di samping hasil, **badge delta** (angka berubah berapa vs baseline), **panel jejak** (klik angka → rumus + input + turunan), **grafik trade-off** (unit cost vs ukuran kapal per rute).

---

## 8. Peta layar (UI-first)

Shell: sidebar kiri = langkah pengerjaan (1–10, dengan status ✓/⚠/placeholder) · bar atas = pemilih kasus + skenario + tombol hitung/optimasi · laci kanan = tab **Jejak** (selalu tersedia) | **Review** (catatan koreksi Milestone A, lihat di bawah) | **Pengaturan** (setelan tampilan per pengguna, disimpan di localStorage browser; wadah semua pengaturan berikutnya).

| # | Layar | Isi utama | Interaksi kunci |
|---|---|---|---|
| 0 | **Beranda** | daftar kasus, kasus contoh (K15 Batam, K21 Gresik, K24 Palu), import JSON / template Excel standar tervalidasi engine, unduh template kosong, export JSON kasus kerja (Tahap 11–12a, §9.5, §4.11) | buka/duplikat kasus |
| — | **Wizard kasus** (pop-up, Tahap 16) | dibuka dari *Kasus baru* (layar 0) atau tombol *Wizard* di bar atas; langkah Mulai → Kawasan & horizon → Tenant & muatan → Pelabuhan → Kapal → Alat B/M → Periksa → Solve → Rangkuman (§4.13) | catatan engine per langkah, draft otomatis |
| 1 | **Soal & Asumsi** | identitas KEK, periode, parameter global (§4.1), tarif | ubah parameter → badge "perlu hitung ulang" |
| 2 | **Tenant & Muatan** | tabel tenant; flow in/out; aturan konversi; kalkulator ton/TEU; grafik proyeksi 20 th | I4, I5 |
| 3 | **Pelabuhan & Rute** | pelabuhan asal/tujuan (draft, LOA, prod.), jarak; peta skematik; tapak KEK + profil batimetri | I8 |
| 4 | **Kapal** | database kandidat per tipe; matriks kompatibilitas bentuk muatan × tipe kapal; filter feasibility per flow (alasan gugur); grafik regresi TCH | lihat kenapa kapal gugur |
| 5 | **Alat B/M** | database alat; produktivitas per bentuk muatan; aturan alat/tambatan dari LOA | I3 |
| 6 | **Armada & Operasi** | per flow: pilih kapal (manual) → kartu rantai frekuensi → port time → sea time → RTD → jumlah kapal; slider tahun; **tabel bandingkan kandidat** + grafik unit cost vs ukuran | I1, I2 |
| 7 | **Biaya Pelayaran** | BBM, TCH, biaya pelabuhan, shipping cost per flow per tahun; komposisi (stacked) | I7 |
| 8 | **Terminal KEK** | tambatan MP/CC & BOR per tahun; jumlah alat; penyimpanan per komoditas; truk dermaga–lapangan; kapal penentu & kedalaman perlu; alur & kolam; trestle vs keruk (grafik batimetri + garis kedalaman perlu per terminal + x*, tiga opsi); staging | I6, I8 |
| 9 | **Investasi & Ringkasan Biaya** | jadwal investasi per tahun; total cost; unit cost; PV; anuitas | I9 |
| 10 | **Optimasi** | objektif, variabel yang dioptimasi, batasan on/off → jalankan → konvergensi, optimum per mode, hasil vs manual, pakai solusi, penjelasan per flow (§6.5, dihitung sejak Tahap 9c) | P6 |
| 11 | **Skenario & Laporan** | bandingkan skenario (KPI berdampingan, dihitung sejak Tahap 10, §9.4), sensitivitas (tornado), rangkuman per fase ala sheet `Rangkuman` + export Excel / PDF (cetak) / JSON / jejak CSV (dihitung sejak Tahap 11, §9.5) | I4, I6, I7, I9 |
| 12 | **Latihan soal** (grup sidebar *Latihan*, Tahap 15) | soal kasus contoh aktif (§4.12): teks penugasan, data yang diberikan, pertanyaan Bagian A/B, tombol *Lihat kunci* per bagian; kasus tanpa soal → daftar kasus yang punya soal | klik nilai kunci → laci jejak |
| 13 | **Peta variabel** (grup sidebar *Telusur*; layar 12 sampai Tahap 15a) | graf seluruh registry: kolom input kiri, lajur per modul, posisi horizontal = tingkat dependensi; input ringkas (per entitas) / rinci (per atribut); filter *hanya rantai terpilih*, cari; kanvas **seret = geser, roda = zoom di titik kursor, klik ganda = perbesar**, tombol −/%/+/*Paskan* (20–200 %), simpul terpilih di luar layar digeser ke tengah; tombol **Ruang**: sembunyikan menu kiri (hanya di layar ini) dan tutup laci (memilih simpul tidak membuka laci yang sudah ditutup); tombol I1–I9 | klik simpul → sorot hulu/hilir + laci jejak |

**Konvensi visual (wireframe 2a, `design/wireframe-2a.fig`, draf menunggu review):**
- Kanvas 1440 px: bar atas 56 px · sidebar 240 px · konten 880 px · laci jejak 320 px (selalu terbuka di wireframe). Sidebar, bar atas, laci jejak = komponen OpenPencil.
- **Gaya (2026-11-21, keputusan pengguna + TasteSkill):** palet datar hitam `#000000`, biru `#56BDCC`, hijau `#90B148`, merah `#AA3A36` di atas putih; netral pendukung `#EEEEEE` (permukaan), `#DEDEDE` (garis rambut), `#555555` (teks sekunder). Tanpa bayangan dan gradien; sudut 2 px (badge) / 4 px (tombol, input); bagian dipisah garis rambut, bukan kartu berbingkai di atas latar abu. Font Chivo (teks) + Chivo Mono (semua angka & kode), bobot 400/500 saja, huruf kalimat, minimum 13 px; judul layar 32, judul bagian 20, judul kartu 16/500, teks 14–16, label 13/500 abu, angka KPI mono 28.
- Peran warna: hitam = teks, tombol utama, langkah aktif, simpul hasil akhir · biru = input yang bisa diedit (penanda kotak 6 px), isi slider, baris terpilih, seri data utama · hijau = `dihitung`, layak, input lengkap, delta membaik · merah = gugur, asumsi, perlu hitung ulang, nilai yang melanggar batas, delta memburuk. Biru & hijau kontrasnya ±2:1 di atas putih → hanya sebagai bidang/penanda dengan teks hitam; merah boleh jadi teks.
- Badge angka: `placeholder` abu `#EEEEEE` (angka placeholder ditulis `#555`) · `dihitung` bidang hijau · `input` bidang biru · `asumsi` bingkai merah · `gugur · <alasan>` bidang merah teks putih · `≠ Excel · A#` bingkai hitam. Bentuk muatan = kode mono berbingkai (CC/CK/PK/GC), bukan warna.
- Layar 6: kandidat gugur tetap tampil (redup + alasan), kelayakan = draft ≤ draft maks pelabuhan & LOA ≤ dermaga ÷ 0,85. Rantai hitung tampil sebagai simpul yang bisa diklik → laci jejak.
- Pola semua layar: label langkah mono (`06 · hasil`), judul 32, satu kalimat 16; bagian dipisah garis rambut; nilai input ditandai kotak biru di kepala kolom atau di samping angka; angka hasil abu + badge `placeholder` sampai engine tersambung; baris terpilih = latar `#EEEEEE` + garis biru kiri 3 px.
- Layar 0: kasus aktif + daftar kasus (K21/K24 "belum diekstrak") + import JSON/Excel. Layar 1: identitas, horizon & fase, parameter global dua kolom, contoh status "diubah", tabel asumsi. Layar 3: tabel 10 pelabuhan (LOA maks = dermaga ÷ 0,85 sebagai turunan), batang jarak rute, tapak & kondisi perairan. Layar 4: matriks bentuk muatan × tipe kapal, regresi TCH, tab per tipe kapal dengan kelayakan per pelabuhan. Layar 5: tabel HMC & MLA, aturan alat/tambatan dari LOA, what-if produktivitas (I3).
- Layar 7: slider I7, KPI, batang komposisi TCH/BBM/pelabuhan per flow, rincian per tahun (badge A11). Layar 9: KPI (NPV biaya total = objektif bawaan), slider discount (I9), jadwal investasi bertumpuk, tabel item investasi. Layar 10: objektif, variabel keputusan (§6.1), sakelar batasan, tombol jalankan, tabel hasil vs manual + batasan aktif, tiga kandidat terbaik per flow. Layar 11: tabel skenario berdampingan, tornado sensitivitas, isi ekspor.
- **Review Milestone A batch 1** (2026-11-22): layar 1 — judul kelompok parameter tebal + garis hitam; judul layar menjadi *Soal & parameter*; tabel asumsi & celah data = **panduan development** (disembunyikan bawaan, ditampilkan lewat Pengaturan → *Catatan development*), bukan saklar model. Layar 3 — tabel **Tarif pelabuhan per kelas** (utama, I–V; tab kapal luar/dalam negeri; labuh, pandu tetap/variabel, tambat beton/dolphin, B/M per ton/TEU; tunda per rentang GT per kelas), semua bisa diedit; kelas tiap pelabuhan tetap di tabel pelabuhan. Layar 5 — rentang LOA → alat per tambatan dan batas maksimum alat per terminal bisa diedit; tombol *Tambah alat* (HMC/MLA, id `eq.baru_*`, nama/harga/produktivitas bisa diedit, bisa dihapus). Layar 7 — sumbu nilai berskala dengan satuan di grafik komposisi; pemilih flow (tenant · arah) untuk rincian per tahun; tabel **biaya pelabuhan per call** per komponen (placeholder). Layar 9 — grafik biaya per tahun menumpuk biaya pelayaran + investasi (sumbu Y Rp miliar, sumbu X tahun operasi). Layar 10 — grafik **konvergensi solver** (§6.2 butir 4). Grafik batang/kolom kini bisa menampilkan sumbu dengan satuan (`xUnit`/`yUnit`).
- Layar 3–4 · **Satuan & isian tabel** (2026-11-22): setiap kepala kolom angka memuat satuannya (`Draft maks, m`, `Dermaga terpanjang, m`, `Kecepatan, knot`, `DWT, t`, …). Tabel pelabuhan memuat kolom **Jarak ke KEK, NM** yang bisa diedit (= `routes[].legs[].distance_nm` rute yang menyinggahi pelabuhan itu; pola round trip → kedua leg diisi sama, tanda ≠ bila data pergi/pulang berbeda); grafik batang jarak di bawahnya hanya visualisasi. Tabel kapal memuat kolom **IMO** (`ships[].imo`, tidak dipakai hitungan; digit periksa IMO divalidasi, merah bila salah, tautan ↗ ke MarineTraffic untuk verifikasi). Titik **TCH pasar** diisi per tipe kapal di layar 4 (`ship_types[].tch_points`: kelas pasar | ukuran DWT/TEU | USD/hari, tambah/hapus, min. 2 untuk regresi); TCH tiap kapal = regresi linier titik-titik itu terhadap DWT/TEU kapal (Tahap 6).
- Layar 3 · **Profil batimetri tapak** (2026-11-21): tabel isian *jarak dari pantai (m) | kedalaman (m LWS, positif ke bawah)* = `kek_site.bathymetry`, dengan pilihan sumber (survei / peta navigasi / dummy), tambah/hapus titik (min. 2), **tempel dua kolom dari Excel** (baris judul dilewati, kedalaman negatif dibaca positif), baris merah + tombol *Urutkan* bila jarak tidak naik (syarat validator `Case`). Di sampingnya grafik profil berskala jarak sebenarnya (`BathyProfile`): muka air, area air biru muda, garis dasar biru, garis putus-putus merah = kedalaman perlu per terminal dari engine (Tahap 8a; satu garis placeholder bila API mati), garis hitam = x* per terminal dan ujung trestle opsi trestle + keruk; titik baris yang disorot ditebalkan. Grafik yang sama dipakai di layar 8.
- Layar 8: kartu per terminal (MP, CC) + grid staging per tahun (kotak hitam = tahun bangun) + tabel penyimpanan + profil batimetri dengan opsi trestle vs trestle+keruk.
- Layar 8 · **perairan (Tahap 8a, 2026-11-24):** tabel *Kapal penentu & kedalaman perlu* (MP, CC, tapak: kapal, LOA, B, T, kedalaman perlu, x*, tahun mulai; nilai desain akhir horizon); *Alur & kolam (PIANC)* (lebar alur + komponen Wm/Wa/Wb/Ws dan rincian Wa, panjang alur, pintu masuk, jarak henti, kolam putar Ø & ha, radius labuh); profil batimetri; tiga kartu opsi **Trestle penuh | Trestle + keruk | Keruk penuh** (per terminal: trestle panjang × lebar, kedalaman ujung, volume keruk, biaya; biaya dasar total; badge *termurah*, *tidak layak* + alasan, selisih % terhadap opsi rencana; tombol *Pakai di rencana* mengubah `plans[0].waterside_mode`; PV tetap placeholder sampai 8b). Truk tampil di tabel penyimpanan per fasilitas dan tabel kebutuhan 20 th.
- Layar 8 · **investasi (Tahap 8b, 2026-11-27):** kartu opsi perairan menampilkan PV th 0 (r = discount rate), nilai terjadwal dan tahun bangun trestle per terminal; *termurah* dan selisih % menurut PV. Tabel penyimpanan: kolom *Investasi Σ · tahun bangun* (fasilitas, alat lapangan & truk, pipa CC). Tabel kebutuhan 20 th menambah baris panjang pipa per flow CC.
- Layar 9 · **jadwal investasi (Tahap 8b):** blok *Pola bangun & harga* — tab pola bangun (`plans[0].staging`: per tahap | saat dibutuhkan), masa konstruksi & dua lookahead (bisa diedit), saklar eskalasi (`params.apply_escalation`, juga di layar 1) + laju eskalasi; slider discount rate kini mengubah input (PV opsi perairan). Grafik biaya per tahun menumpuk biaya pelayaran (Σ flow) + investasi infrastruktur / alat / penyimpanan dari th `invest_start_year`; tabel *Jadwal investasi* (item × tahun bangun, Rp miliar, semua sel bisa ditelusuri) dan tabel *Item investasi* (kategori, tahun bangun, Σ nominal) berbadge `dihitung`. KPI investasi Σ dihitung; total cost, anuitas, NPV tetap placeholder (8c).
- Layar 9 · **agregasi & objektif (Tahap 8c, 2026-11-27):** KPI dihitung — total biaya th 1–T (nominal), anuitas unit cost Rp/t & Rp/TEU (cara K15, dengan levelized di bawahnya), NPV biaya total = objektif (bidang hitam); slider discount rate (I9) menghitung ulang NPV, beban modal, PV UC & anuitas langsung. Bagian *Total cost per tahun*: kolom bertumpuk pelayaran + beban modal + O&M (tahun operasi) dan tabel per tahun (baris = tahun; kolom TC, pelayaran, beban modal, O&M, kapasitas menganggur Rp M; UC & PV UC Rp/t dan Rp/TEU, rb). *Alokasi per flow*: slider tahun UC, tabel flow × (pelayaran langsung Σ, bagian biaya bersama Σ, biaya flow Σ, UC th t, anuitas, levelized) + baris Σ flow ton & Σ flow TEU; catatan kapasitas menganggur per grup. Blok *Beban modal & O&M*: umur ekonomis 7 kategori + O&M infra & alat (bisa diedit). Grafik investasi + pelayaran 8b menjadi *Arus kas* (nominal tahun bangun). Semua angka berbadge `dihitung` dan bisa ditelusuri; bar atas: optimasi placeholder. Layar 3: baris tapak menampilkan lebar trestle per terminal, tinggi & panjang maks trestle, panjang trestle opsi trestle + keruk.

**Tema, responsif & aksesibilitas (Tahap 13b, 2026-12-05; keputusan pengguna: semua opsi rekomendasi):**
- **Token semantik** (`web/src/index.css`, `@theme`): nama lama dipertahankan sebagai peran — `white` = latar/kertas, `hitam` = tinta (teks & garis utama), `permukaan`, `garis`, `abu` = teks sekunder, `abu-muda` = elemen non-teks redup (seri grafik), `biru`/`hijau`/`merah` = bidang, lencana, garis aksen, `biru-teks` / `hijau-teks` = teks berwarna, `pekat` = teks di atas bidang biru/hijau (lencana `input`/`dihitung`, simpul hulu peta; selalu gelap). Pasangan di kode: `bg-white` + `text-hitam` (normal), `bg-hitam` + `text-white` (aktif/terbalik) — ikut terbalik di tema gelap tanpa kelas tambahan. Grafik & peta variabel memakai `var(--color-…)` (konstanta `C` di `charts.tsx`; teks sumbu = `abu`).
- **Nilai:** terang = palet pengguna + `biru-teks #1B7380` (5,5:1 di putih, 4,8:1 di permukaan), `hijau-teks #4D6B1A` (6,1:1), `abu-muda #9A9A9A`; biru `#56BDCC` (2,2:1) & hijau `#90B148` (2,4:1) tidak lagi dipakai untuk teks di latar terang (keputusan: varian gelap khusus teks). Gelap = latar `#121212`, tinta `#E8E8E8` (15,3:1), permukaan `#222222`, garis `#3A3A3A`, abu `#A3A3A3` (7,4:1 / 6,3:1), abu-muda `#6A6A6A`, merah `#E07A74` (6,4:1, juga untuk bidang `gugur` dengan teks gelap), biru & hijau asli untuk teks (8,5:1 / 7,6:1).
- **Pemilihan tema:** tab Pengaturan laci → *Tema tampilan* Ikut sistem (bawaan, `prefers-color-scheme`, ikut berubah langsung) / Terang / Gelap; disimpan di localStorage `tpt-planner.theme`; dipasang sebagai `<html data-theme="dark">` oleh skrip awal di `index.html` (tanpa kedip) dan `lib/theme.ts`; varian Tailwind `dark:` terikat ke atribut itu (logo dibalik `dark:invert`). **Cetak / PDF selalu terang** (`@media print` mengembalikan token terang).
- **Font** Chivo & Chivo Mono variabel dibundel dari Fontsource (`@fontsource-variable/chivo`, `…/chivo-mono`, SIL OFL) — tanpa permintaan ke Google Fonts, offline tampil sama.
- **Responsif:** ≥ 1280 px = tata letak kanvas di atas; 1024–1279 px = sidebar ringkas (nomor + status, nama di `title` & teks pembaca layar), laci jejak melayang di kanan (bayangan, Esc menutup); 768–1023 px sama, dua kolom (`Split`, parameter, investasi) bertumpuk dengan garis atas; < 768 px = sidebar di balik tombol menu (≡, panel + tirai, memilih langkah menutup panel), bar atas hanya menu · tahun · status (titik, teks untuk pembaca layar) · Hitung ulang · Jejak; skenario, nama kasus, ringkasan optimasi muncul bertahap di layar lebih lebar. Laci jejak mulai tertutup di bawah 1280 px. Tabel, grafik batang, dan daftar tab digulir di dalam wadahnya; halaman tanpa gulir horizontal di 375 / 768 / 1440 px (dites layar 0–12). Grid rantai hitung layar 6: 2 / 3 / 6 kolom; KPI & kartu opsi turun baris.
- **Aksesibilitas (target WCAG 2.1 AA):** tautan *Lompat ke konten*; `focus-visible` biru 2 px; tab = `tablist`/`tab` dengan roving tabindex, panah kiri/kanan · Home · End; laci: fokus pindah ke laci saat melayang, Esc menutup & fokus kembali ke pemicu; tombol ikon ber-`aria-label`, menu ber-`aria-expanded`/`aria-controls`, status bar atas `role=status`; catatan review selesai redup 70 % (bukan 50 %); `prefers-reduced-motion` mematikan transisi. Pemeriksaan otomatis axe-core (aturan wcag2a/aa, 21a/aa) di layar 0–12 + tab Pengaturan & Review, tema terang & gelap, kasus K15 & K24: **0 pelanggaran**. Pengecualian sadar: simpul tak terkait di peta variabel diredupkan 30 % saat ada sorotan (konteks, bukan konten).

**Jejak & peta variabel (Tahap 3, 2026-11-21):**
- Angka yang bisa ditelusuri = garis bawah titik-titik abu (`Tv` di `web/src/components/trace.tsx`); klik → laci jejak. Angka aktif dibingkai biru 2 px. Semua angka hasil dan input yang tampil di layar 6–9 bisa diklik.
- Laci jejak (dari registry): konteks (flow · kapal · tahun / terminal), label, nilai (input = nilai kasus aktif, hitam; turunan = placeholder abu), badge jenis, simbol + id, **keterangan singkat apa variabel ini**, chip **Tampil di layar** (klik = pindah layar), rumus atau `case_path`, SPEC §, sel Excel; daftar **Dihitung dari** (klik = telusuri ke hulu, konteks tetap), chip **Dipakai untuk menghitung**, keterangan juga muncul sebagai tooltip di angka, masukan, dan simpul peta; jumlah hulu/hilir, tombol "Buka di peta", tombol ← riwayat; catatan `≠ Excel · A#` dari ringkasan audit di registry. Tab Pengaturan bisa menyembunyikan keterangan, catatan ≠ Excel, catatan "tidak ada temuan audit" (bawaan: **tersembunyi**), dan catatan nilai placeholder.
- **Review Milestone A** (2026-11-22): catatan koreksi `{screen, varId?, topic, text, done}` dengan topik nama / keterangan / rumus / dependensi / satuan / data / tampilan / lainnya. Dicatat dari tab Jejak (*Catat koreksi* → terkait variabel yang dilihat) atau tab Review (catatan layar aktif, opsional dikaitkan ke variabel jejak). Tab Review: progres layar ditinjau (x/13, centang per layar), filter layar ini / terbuka / semua, tandai selesai, hapus, *Salin semua (Markdown)*. Sidebar menampilkan jumlah catatan terbuka dan ✓ per layar. Disimpan di localStorage dan, saat dev server berjalan, disinkronkan ke **`v2/review/notes.json`** (plugin Vite `/__review`, GET/POST; versi lebih baru menang) supaya agen bisa membaca dan menerapkan koreksi ke registry/SPEC lalu menandainya selesai.
- Peta variabel: simpul input = penanda kotak biru; keputusan = bingkai putus-putus hitam; turunan/metrik = bingkai garis rambut; objektif = bidang hitam. Sorot: **hulu = bidang biru** (sisi biru 2 px), **hilir = bidang `#EEEEEE` + bingkai hitam** (sisi hitam), terpilih = bingkai biru 2 px, lainnya redup 30 %.

Setiap layar di tahap UI-first menampilkan data K15 (dari JSON contoh) dan angka hasil berlabel **`placeholder`** sampai engine modul itu tersambung (lalu label berubah jadi **`dihitung`** + bisa dilacak).

---

## 9. Arsitektur v2

### 9.1 Stack (diputuskan: React + engine Python, tanpa DB)
| Lapisan | Pilihan | Alasan |
|---|---|---|
| Desain UI | **OpenPencil** via MCP (`D:\LAH\TPT\.mcp.json`) | wireframe Tahap 2a, review lewat komentar kanvas |
| UI | **React + TypeScript + Vite**, Tailwind | ringan, jalan di Windows tanpa Nix |
| State UI | Zustand (atau Context) — `Case` + `Scenario` aktif + hasil hitung terakhir | |
| Grafik | Recharts / ECharts | proyeksi, trade-off, batimetri |
| Peta variabel | React Flow (atau SVG custom) | graf dependensi dari Registry |
| API | **FastAPI**, tipis: `/cases`, `/calculate`, `/compare`, `/optimize`, `/registry` | satu proses lokal |
| Engine | **Python murni** (`tpt_engine`), model data **Pydantic** | satu sumber kebenaran rumus; dites pytest |
| Optimizer | **HiGHS** via `highspy` | MILP optimum global |
| Tipe bersama | OpenAPI dari FastAPI → `openapi-typescript` | tipe TS di UI selalu sinkron dengan Pydantic |
| Persistensi | file JSON kasus di `v2/cases/` (+ upload/download) | tanpa database |
| Excel | openpyxl — dependensi runtime sejak Tahap 11 (export .xlsx); juga ekstraksi K15, import workbook di Tahap 12 | |
| Lingkungan | `uv` (Python 3.13) + Node | keduanya sudah ada di mesin ini |

Selama Tahap 2–3 (UI placeholder) web membaca JSON kasus langsung sebagai mock, jadi UI bisa jalan tanpa backend.

**API (Tahap 4, keputusan pengguna 2026-11-22):**
- **Dev:** FastAPI (`uv run --project engine uvicorn tpt_api.app:app`, :8000, konfigurasi `api` di `.claude/launch.json`) berdampingan dengan Vite; Vite mem-proxy `/api` → :8000 (`TPT_API_URL` untuk mengganti target). Semua rute di bawah `/api`.
- **Jalan-lokal (Tahap 13a, keputusan pengguna 2026-11-29: paket jalan-lokal sebelum polishing UI):** satu perintah `v2/tools/run.ps1` (peluncur klik-dua-kali `v2/Vesper.cmd`, `-ExecutionPolicy Bypass` hanya untuk skrip itu) → pertama kali `uv sync` + `npm ci`, build web bila `web/dist/index.html` lebih tua dari `web/src`, `web/public`, `cases/*.json`, `index.html`, `package.json`, `vite.config.ts` (atau `-Rebuild`), lalu uvicorn tanpa reload di **satu port** (bawaan 127.0.0.1:8000, `-Port`, `-Lan` = 0.0.0.0) dan membuka browser. FastAPI memasang build web di `/` sebagai mount terakhir (`mount_web`, env `TPT_WEB_DIST`; `/api`, `/docs`, `/openapi.json` tetap didahulukan); router UI berbasis hash sehingga cukup berkas statis. Cache: `assets/*` (berhash) `immutable`, lainnya `no-cache`. Build tidak ada → `/` = halaman petunjuk (503). Sinkron catatan review ke `review/notes.json` hanya di dev server Vite (`import.meta.env.DEV`); di build catatan tetap di browser. Prasyarat & panduan instalasi Windows: `v2/README.md` (bukan dokumen baru). Node hanya dibutuhkan untuk build.
- **Rute:** `GET /api/health`, `GET /api/cases` (file `cases/*.json` + status validasi), `GET /api/cases/{id}`, `POST /api/calculate`, `POST /api/compare` (Tahap 5), `POST /api/voyage` (Tahap 14c, inti voyage §5.10), `GET /api/cases/{id}/exercise[/key]` (Tahap 15, soal latihan §4.12), `GET /api/wizard/schema`, `POST /api/wizard/rows`, `POST /api/wizard/build` (Tahap 16a), `POST /api/wizard/solve` (Tahap 16b, §4.13); mode multi (Tahap 17a–17b, §9.6): `/api/auth/*`, `/api/admin/users`, `/api/ws/*`, `/api/jobs*` (antrean hitung berat; endpoint hitung berat sinkron → 409 di mode multi), Tahap 17c: `/api/ws/shared`, `/api/ws/cases/{id}/shares[/…]`, `/api/ws/cases/{id}/duplicate`, `/api/me/export`, `DELETE /api/me`, `/api/admin/audit`; `GET /api/health` menambah `mode`, `POST /api/optimize` (Tahap 9b, §6.4), `POST /api/scenarios`, `POST /api/sensitivity` (Tahap 10, §9.4).
- **`/calculate`:** request `{case, modules: ["demand"], plan_id?, ship_by_flow?}` — kasus aktif dikirim utuh (termasuk editan UI, tanpa state server). Respons **berkunci id registry**: `{modules, plan_id, ship_by_flow, computed: [id…], values: {id: {flow|ship: angka | seri[20]}}, units: {flow: ton|TEU}, warnings}`. `computed` = daftar variabel yang dihitung engine → UI mengganti badge `placeholder` dengan `dihitung`. Modul yang belum ada → 422. Tahap 8a: modul `waterside` (menarik `terminal`); variabel berkunci id terminal atau `site` (lingkup `site×year`), `storage.trucks` dihitung modul ini; respons menambah `waterside_options`, `governing_ships`, `channel_parts`. Tahap 7b: modul `storage` (menarik `voyage`); variabel penyimpanan berkunci flow + `total`, alat lapangan berkunci id alat. Tahap 7a: modul `terminal` (menarik `voyage`); variabel terminal berkunci id terminal (`MP`, `CC`). Tahap 6: modul `shipcost` (menarik `voyage`), respons menambah `port_breakdown` (flow → komponen → seri Rp/call); `/compare` ikut menghitung biaya tiap kandidat (kolom Rp/satuan layar 6). Tahap 5: modul `voyage` (menarik `demand`), request menerima `equipment_by_terminal`, respons menambah `equipment_by_terminal`, `reasons` (alasan kapal terpilih gugur) dan `feasibility` (flow → kapal kompatibel → `{ok, reasons, notes}`, dipakai layar 4).
- **`/compare` (keputusan pengguna 2026-11-22):** request `{case, flow_id, plan_id?, ship_by_flow?, equipment_by_terminal?}` → `{flow_id, unit, equipment_id, rows: [{ship_id, compatible, feasible, reasons, notes, selected, values: {id registry: angka | seri}, error}]}` untuk semua kapal kasus; rantai §5.1–5.3 dihitung untuk yang kompatibel (termasuk yang gugur, agar posisinya terlihat). Dipanggil hanya oleh layar 6 (`useCompare`), bukan setiap /calculate.
- **Web memilih mock vs API otomatis:** `useEngineSync` (dipasang di App) mengirim kasus ke `/calculate` dengan debounce 300 ms setiap kali kasus/kapal terpilih berubah (dan saat Hitung ulang); bila API tak terjangkau, angka kembali ke placeholder dengan catatan "API tidak aktif" dan dicoba lagi tiap 5 detik. Kasus awal tetap dibundel dari `cases/k15-batam.json` agar UI terbuka tanpa API; `registry.json` tetap mock sampai `/registry`.
- **Hasil tidak lengkap (Tahap 14a):** `CalcResult.incomplete` = flow yang rantai pelayarannya tidak terhitung (tanpa kapal, kapal tidak ada, RTD > hari operasi, galat biaya) → alasan; semua total memakai flow yang terhitung saja, UI menandainya. `/optimize` menambah catatan per flow tanpa kapal layak.
- **Tipe:** `tools/export_openapi.py` → `web/src/api/openapi.json` → `npm --prefix web run gen:api` (openapi-typescript, dipasang terpisah di `web/tools/gen-api` karena butuh TypeScript 5 sedangkan web TypeScript 7) → `src/api/openapi.ts`; `src/api/case.ts` hanya alias `components['schemas'][…]`. FastAPI memakai `separate_input_output_schemas=False` agar satu tipe per model. Test gagal bila `openapi.json` basi. Database hanya dipertimbangkan bila nanti butuh multi-user — **bukan** di roadmap ini. Kode v1 tidak dibuang; boleh jadi referensi.

### 9.2 Struktur folder
```
v2/
├─ docs/            01_SPEC.md, 02_ROADMAP.md
├─ blueprint/       index.html (peta variabel & layar, statis)
├─ design/          wireframe-2a.fig (OpenPencil, Tahap 2a), _preview/ (PNG pratinjau)
├─ cases/           k15-batam.json, case.schema.json  ← satu file = satu kasus
├─ engine/          (proyek uv)
│  ├─ src/tpt_engine/domain/     model Pydantic Case/Scenario, satuan
│  ├─ src/tpt_engine/calc/       demand, cargo, vessel, voyage, shipping_cost, core (inti voyage, Tahap 14c),
│  │                             terminal, storage, waterside, investment, aggregate
│  ├─ src/tpt_engine/registry.py, trace.py
│  ├─ src/tpt_engine/optimizer/  candidates, evaluate, enumerate (Tahap 9a), milp (highspy), service (/optimize) (9b)
│  ├─ src/tpt_engine/scenario/   overrides, compare (KPI skenario), sensitivity (tornado) (Tahap 10)
│  ├─ src/tpt_engine/report/     summary (rangkuman per fase), xlsx (export Excel), trace (jejak CSV) (Tahap 11)
│  ├─ src/tpt_engine/template/   workbook (template Excel standar: tulis/baca, rute otomatis, acuan) (Tahap 12a)
│  ├─ src/tpt_api/               FastAPI (app.py; rute /api/*)
│  └─ tests/                     unit + golden K15
├─ web/             (Vite) src/api (openapi.json → openapi.ts via openapi-typescript, case.ts alias tipe, client.ts), src/screens/S00..S13,
│                   src/components (ui, shell, trace, Report), src/charts, src/lib (case, engine, format, registry, report),
│                   src/mock (case + placeholders + registry.json), src/store.ts (Zustand)
└─ tools/           run.ps1 (jalan-lokal satu port, Tahap 13a; peluncur ../Vesper.cmd = v2/Vesper.cmd), dev.ps1, check.ps1, extract_k15.py (pemetaan sel khusus K15), export_schema.py, dump_registry.py (registry → web/src/mock/registry.json),
                    export_openapi.py (OpenAPI → web/src/api/openapi.json), check.ps1 (semua cek), dev.ps1 (jalankan API + web lokal),
                    diff_k15.py (laporan selisih engine vs Excel K15 per flow + penyebab, memakai engine/tests/excel_k15.py),
                    opt_k15.py (optimizer K15: ruang keputusan, prakalkulasi, Evolver vs optimum enumerasi)
```

### 9.3 Registry & jejak (inti "interaksi variabel")
```python
@dataclass(frozen=True)
class VarDef:
    id: str                    # "voyage.rtd"
    label: str                 # "Round Trip Days"
    unit: str                  # "hari"
    scope: str                 # "global" | "flow" | "flow×year" | "terminal×year" | ...
    kind: str                  # "input" | "derived" | "decision" | "objective"
    formula: str               # teks rumus untuk ditampilkan
    deps: tuple[str, ...]      # id variabel lain
    excel_ref: str | None = None   # "Model!M195"
```
Registry diekspos lewat `/registry`; hasil `/calculate` membawa nilai + `deps` aktual → UI menggambar graf, menyorot hulu/hilir, dan menampilkan "kenapa angka ini".

**Implementasi Tahap 3 (2026-11-21)** — `engine/src/tpt_engine/registry.py`, 173 variabel (100 input, 4 keputusan, 64 turunan, 4 metrik, 1 objektif):
- `VarDef` ditambah: `impl` (Tahap 4: fungsi engine `"modul:fungsi"` di bawah `tpt_engine.calc`, dari `IMPL`; dites dapat diimpor dan sama dengan `calc.run.COMPUTES`), `section` (§ SPEC), `audit` (ID A1–A25), `case_path` (input), `screens` (layar tempat tampil), `symbol`, `note`, `desc` (keterangan 1–2 kalimat untuk pengguna, di `registry_desc.py`; test mewajibkan setiap variabel punya). `kind` ditambah **`metric`** = angka laporan yang tidak dipakai variabel lain (utilisasi, Rp/t pelayaran, BOR realisasi, anuitas).
- Id: input `in.<entitas>.<atribut>`, keputusan `dv.*`, objektif `obj.npv`; turunan `<modul>.<nama>` dengan modul = file `calc/` (demand, cargo, vessel, voyage, shipcost, terminal, storage, waterside, invest, agg).
- **Input per atribut** (keputusan pengguna): satu simpul per field `Case` yang dipakai rumus; `case_path` memakai `nama[kunci]` untuk elemen list yang dipilih konteks (flow, ship, port, route, terminal, equip, …). Tampilan graf bisa meringkasnya per entitas (17 kelompok).
- Turunan = satu per baris rumus §5; beberapa baris dipecah agar jejak berguna (BBM liter vs Rp, port time KEK/ext/total, biaya pelabuhan per call vs per tahun, V ballast/daya AE/SFOC/kapasitas TEU efektif) dan beberapa ditambah: utilisasi, Rp/t pelayaran, alat lapangan, investasi total.
- Ringkasan temuan audit (`AUDIT`) dan interaksi I1–I9 (`INTERACTIONS`, titik awal penelusuran) ikut di registry.
- Test (`engine/tests/test_registry.py`): id unik, deps ada, **tanpa siklus** (Kahn + test deteksi), **tanpa simpul yatim** (input selalu dipakai, turunan selalu punya masukan, hanya metric/objective boleh jadi ujung), semua simpul mencapai metric/objective, objektif dipengaruhi keempat keputusan, §4.1–4.9 & §5.1–5.9 tercakup, `case_path` ada di model `Case`, `web/src/mock/registry.json` sinkron.
- Web membaca `registry.json` (hasil `tools/dump_registry.py`) sebagai mock sampai `/registry` ada. Graf: **SVG custom** (keputusan pengguna; tanpa dependensi baru). Tata letak = lajur per modul (baris) × tingkat dependensi (kolom, `depth`), karena ±70 dependensi berada di dalam modul yang sama sehingga kolom-per-modul tidak bisa mengalir kiri→kanan.

### 9.4 Skenario & sensitivitas (Tahap 10)
**Keputusan pengguna (2026-11-28):** skenario disimpan di **file kasus** (`Case.scenarios`, §4.10); rencana skenario = **rencana tersimpan**, atau **optimasi ulang** (flag per skenario, MILP tanpa per mode & penjelasan, ±4 s), atau **diwarisi** dari basis (skenario tanpa basis: `plans[0]` kasus setelah override-nya) — bawaan diwarisi (dampak parameter pada rencana yang sama); tornado dengan **rencana dikunci** dan rentang bisa diedit; pemilih skenario di bar atas **memuat skenario ke kasus aktif** (perubahan parameter & rencana ditulis sebagai input berubah, layar 1–10 terhitung ulang; "Kasus" = kembali ke kasus kerja sebelumnya); baseline badge delta = kolom skenario pertama, bisa dipilih.

**Engine** — paket `tpt_engine/scenario/`:
- `overrides.py` — `parse`, `resolve` (jalur → wadah & jalur konkret; wildcard melewati elemen tanpa field, jalur yang tidak cocok sama sekali → `OverrideError`), `apply_overrides` (set/scale/add; nilai opsional kosong tidak diskalakan; field bulat dibulatkan), `apply_to_case` (dump → override → `Case.model_validate`, galat jelas), `merge_changes` (perubahan berantai relatif ke kasus asal).
- `compare.py` — `resolve` skenario (memo; override basis lalu skenario; rencana: tersimpan > optimasi ulang > basis > `plans[0]`), `kpi_of` (`scn.kpi`: NPV, Σ TC, anuitas & levelized Rp/t & Rp/TEU, investasi awal (tahun bangun ≤ 0) & total, Σ beban modal, Σ menganggur, Σ kapal tahun T, tambatan per terminal tahun T, mode perairan), `evaluate_scenarios` (kolom kasus aktif `__active__` + skenario; galat per skenario tidak menghentikan yang lain; `changes` konkret untuk "Muat").
- `sensitivity.py` — `sensitivity` (`sens.tornado`): titik bawah & atas per parameter atas kasus skenario basis dengan rencananya dikunci, Δ KPI (%) vs basis, urut menurut rentang dampak NPV; parameter bawaan `DEFAULT_PARAMS`: harga BBM ±20 %, kurs ±10 %, growth ±1 pp, discount rate 8–12 % (set), produktivitas alat B/M ±20 %, BOR maks 0,6–0,8 (set), harga satuan investasi ±20 % (unit_prices + harga alat), tarif pelabuhan ±20 %.
- API 0.7.0: `POST /api/scenarios` (`ScenarioRequest`: kasus — plans[0] = rencana manual UI —, `scenario_ids`, `include_active`, `time_limit` → `ScenarioResponse`), `POST /api/sensitivity` (`SensRequest`: kasus, `scenario_id`, `params` (kosong = bawaan), `kpis` → `SensResponse` dengan `defaults`).
- Registry 228 variabel (+ input `in.scenario`, metrik `scn.kpi`, `sens.tornado`; `impl` "scenario.<modul>:fungsi").

**Web (layar 11, badge dihitung):** tabel skenario (nama, basis, sumber rencana: warisi / optimasi ulang / simpan rencana aktif, ringkasan override, duplikat, hapus — skenario yang jadi basis tidak bisa dihapus); tambah dari kasus aktif (rencana manual tersimpan) atau dari hasil optimasi layar 10; editor override (preset HSD +20 %, kurs +10 %, growth +1 pp, discount 12 %, BOR 0,6, harga investasi +20 %; jalur/mode/nilai/label bisa diedit) — semua editan = input berubah pada `scenarios`; perbandingan KPI berdampingan (kolom kasus aktif + skenario, baseline radio, badge Δ: biaya dalam %, hijau = lebih murah; jumlah kapal Δ unit; tombol Muat per kolom; Kembali ke kasus); tornado bertanda dari engine (`TornadoSigned`: batang dari sumbu nol ke Δ di tiap ujung, hijau = NPV turun, merah = naik; label nilai parameter) dengan pemilih basis & editor rentang. Bar atas: pemilih skenario (`ScenarioPicker`). Store: `scen`, `sens`, `runScenarios`, `runSensitivity`, `setScenarios`, `loadScenario`, `restoreCase`, `activeScenario`; kasus yang dikirim = plans[0] dengan pilihan manual UI. Mock `SCENARIOS`/`TORNADO` dan komponen `Tornado` lama dihapus. Rangkuman & export = Tahap 11 (placeholder).

**Validasi** (`tests/test_scenario.py`): override set/scale/add + pemilih kunci & wildcard = edit manual (kasus asal tidak berubah, perubahan berantai), galat jalur/nilai/validasi; integritas (basis tak dikenal, siklus, id ganda); skenario bawaan K15 (Evolver = kasus aktif = Rp 105,179 T; Optimum v2 = Rp 102,628 T, keruk; HSD +20 % mewarisi rencana optimum, NPV naik, satu perubahan); KPI = calculate() langsung; rantai basis + rencana tersimpan + galat per skenario; tornado (titik nol = basis, BBM ↑ → NPV ↑, discount ↑ → NPV ↓, discount 12 % = Rp 88,00 T = layar 9 I9, growth ↑ → NPV ↑, urut); API.

**Hasil K15:** Evolver Rp 105,179 T · Optimum v2 Rp 102,628 T (−2,43 %) · HSD +20 % dari optimum Rp 113,607 T (+8,01 % vs Evolver; +10,70 % vs optimum); evaluasi tiga skenario ±4 s (optimasi ulang). Tornado (rencana Evolver, ±0,15 s): discount rate 8–12 % +21,08 / −16,33 %, BBM ±20 % ∓10,72 %, growth ±1 pp −5,43 / +4,66 %, tarif pelabuhan ±3,32 %, kurs ±2,81 %, produktivitas alat +0,70 / −0,44 %, harga investasi ±0,51 %, BOR maks +0,01 / 0 %. Verifikasi browser: tabel KPI (Δ −2,43 % & +8,01 %), tornado terurut, muat HSD +20 % lewat bar atas → layar 9 Rp 113,61 T (5 input berubah), kembali ke kasus → Rp 105,18 T tanpa input berubah; skenario baru dari kasus aktif + kurs +10 % → Rp 108,132 T (+2,81 % = titik tornado kurs).


### 9.5 Laporan & export (Tahap 11)
Keputusan pengguna (2026-11-29, dialog, semua rekomendasi; §13 no. 15): xlsx dibuat **di engine** (openpyxl runtime); PDF = **cetak browser** (tampilan laporan + `@media print`, "Save as PDF", tanpa dependensi); rangkuman = **blok ala sheet `Rangkuman`, isi dari engine** (bukan tiruan tata letak sel; blok investasi sheet itu rusak, A34); kolom fase = **nilai akhir fase**; cakupan = **kasus aktif + lembar skenario bila sudah dihitung**; import workbook Excel mahasiswa **ditunda ke Tahap 12** (ekstraksi K21/K24); jejak CSV = **semua variabel, format panjang**.

**Rangkuman** (`report/summary.py`, `rpt.summary`, `POST /api/report` → `Summary`): kolom = `horizon.phases` (K15 Pendek th 1–5 / Menengah 6–10 / Panjang 11–20). Nilai keadaan (tambatan, panjang dermaga, BOR, alat, arus muatan, lapangan & penyimpanan, frekuensi, kapal, RTD, utilisasi, kedalaman, trestle, keruk) = tahun terakhir fase; arus biaya & investasi (biaya pelayaran, `invest.*`, TC, beban modal, O&M, menganggur) = Σ dalam fase (satuan Rp, fase pertama memuat tahun bangun sejak `invest_start_year`), kolom Total = Σ horizon; skalar (NPV, anuitas, levelized) hanya di kolom Total; teks (kapal per fase, alat, mode). Blok: identitas & rencana · tambatan & alat (Rangkuman B1:F23) · arus bongkar muat (B4:E6, I3, P4) · lapangan & penyimpanan (I1:AA35, DW17) · armada per flow (CL13:CV34) · biaya pelayaran · perairan · jadwal investasi (pengganti DW2:EE24, A34) · biaya total & objektif. Setiap baris = satu variabel registry + kunci (`var`, `key`) → klik ke laci jejak (konteks flow/terminal, tahun akhir fase); `group`/`item` untuk subjudul & tabel pivot; daftar audit = union `audit` variabel baris + A34. Tidak ada rumus baru.

**Export** (`POST /api/export/xlsx`, `POST /api/export/trace`; `ReportRequest` = kasus kerja + hasil `/scenarios` & `/sensitivity` terakhir bila ada + label): workbook lembar Rangkuman (blok per fase + kolom Variabel/Kunci/Audit), Armada (demand, frekuensi, kapal, RTD, utilisasi per tahun + kapal terpilih per tahun), Biaya (pelayaran, alokasi bersama, biaya flow, beban modal, O&M, menganggur, TC, UC per tahun), Investasi (`invest.*` per tahun bangun), Skenario (KPI berdampingan + tornado, atau catatan "belum dihitung"), Asumsi & audit (temuan A* terdampak + `assumptions`), Jejak (= CSV). Nilai, bukan rumus. Jejak CSV: kolom `var_id, nama, key, tahun, nilai, satuan, kind, section, excel_ref, audit`, satu baris per variabel × kunci × tahun (K15: 8.903 baris), satuan ganda registry diselesaikan per flow/kelompok, tahun investasi sejak tahun bangun, skalar tanpa tahun; pemisah koma, titik desimal, UTF-8 BOM. Nama file `<meta.id>_<skenario|kasus>_<YYYY-MM-DD>.<ext>` (label = id skenario yang dimuat ke kasus aktif). JSON = kasus kerja (plans[0] dengan pilihan manual UI, `scenarios` ikut), dibuat di web tanpa API.

**Import JSON** (`POST /api/cases/validate`, body = isi file): `Case.model_validate` penuh (skema + integritas, termasuk skenario); 422 → `detail` = daftar `{loc, msg}` per field (tanpa `input`); layar 0 menampilkan galat dan kasus aktif tidak berubah. Lolos → `openCase` (kasus kerja & baseline baru, kapal dari plans[0], hasil optimasi/skenario lama dibuang). API mati → cek bentuk dasar saja, dengan catatan "belum divalidasi engine".

**Web:** layar 11 bagian bawah — rangkuman per fase (tab per blok, subjudul kelompok, badge dihitung, dimuat ulang tiap `/calculate` selesai atau hasil skenario/tornado berubah) dan daftar export (Excel, cetak/PDF, JSON, CSV); tombol header Export PDF/Excel aktif; tanpa API: Excel/PDF/CSV nonaktif dengan keterangan, JSON tetap. Cetak (`ReportPrint`, A4 tegak, margin 12 mm): kepala (kasus, rencana, mode, alat) + KPI, blok rangkuman rapat (blok armada, biaya pelayaran, tambatan = tabel pivot satu baris per flow/terminal dengan sel "P · M · P"), KPI skenario, tornado, asumsi kunci (status ≠ dari_excel) + temuan audit (perilaku v2) dua kolom; ±4 halaman (headless Edge tanpa skenario/tornado: 4 halaman). Bar atas, menu, laci jejak disembunyikan saat cetak.

**Validasi** (`tests/test_report.py`): nilai fase = indeks akhir fase / Σ (fase 1 termasuk th 0), cocok dengan sheet Rangkuman K15 (tambatan MP 1/2/3 = C3:E3, arus GC pendek 3.646.518,75 t = C5); xlsx dibaca ulang = `calculate()` (NPV, anuitas, kapal per fase, tambatan CC) dan lembar Skenario memuat Rp 105,179 / 102,628 / 113,607 T + tornado; CSV = Σ panjang seri, metadata registry; API: round trip JSON = `model_dump()`, galat per field (`params.bor_max`, `flows.0.unit`), header nama file.

---

### 9.6 Multi-user (Tahap 17)
Keputusan pengguna (2026-12-07, dialog; berlaku 17a–17c): **kode akses lewat email** (tanpa sandi), **pendaftaran terbuka dengan batas akun**, **SQLite + modul `sqlite3` bawaan** (tanpa dependensi baru — VPS 1 vCPU/1 GB), **simpan manual (versi) + draft otomatis**, **mode lewat env `VESPER_MODE`** (`local` bawaan = perilaku lama tanpa login/DB; `multi` = akun & ruang kerja). Tahap dipecah **17a** akun & ruang kerja · **17b** antrean hitung berat · **17c** berbagi, keamanan dasar, uji paralel.
- **Lapisan:** paket `tpt_api/multi/` (`config`, `db`, `mail`, `auth`, `workspace`); engine tidak berubah dan tetap tanpa state — endpoint hitung menerima kasus utuh seperti sebelumnya. Middleware `guard`: di mode multi semua `/api/*` butuh sesi kecuali `/api/health` dan `/api/auth/*` (401 `belum masuk`); web statis tetap terbuka (aplikasi menampilkan layar masuk). Di mode lokal rute `/api/auth/*`, `/api/admin/*`, `/api/ws/*` menjawab 404.
- **Konfigurasi (env):** `VESPER_DB` (bawaan `~/.vesper/vesper.db`, di luar repo; `v2/.gitignore` mengabaikan `*.db`), `VESPER_SECRET`, `VESPER_ADMIN_EMAILS`, `VESPER_MAX_USERS` (50), `VESPER_SMTP_*` (smtplib bawaan, STARTTLS/SSL), `VESPER_MAIL_BACKEND` (`smtp` bila ada host, selain itu `console` = dicatat ke log; `memory` untuk test), `VESPER_COOKIE_SECURE`, `VESPER_SESSION_DAYS` (14). Panduan di `v2/README.md`.
- **Database (v1, migrasi berurutan `PRAGMA user_version`, WAL, foreign key):** `users` (email unik, nama, peran admin/user, status active/disabled), `login_codes` (hash HMAC-SHA256 dengan `VESPER_SECRET`, kedaluwarsa, percobaan), `sessions` (hash SHA-256 token), `cases` (pemilik, nama, asal `contoh:<id>`/`wizard`/`import`/`baru`, versi terakhir, hapus lunak), `case_versions` (nomor, catatan, JSON Case, penulis), `case_drafts` (satu slot per kasus). 17b/17c menambah migrasi (jobs/results, shares/audit_log).
- **Akun:** `POST /api/auth/request-code` {email} → kode 6 digit (10 menit, sekali pakai, kode lama dibatalkan; maks 3 permintaan/15 menit/email → 429; email baru ditolak 403 bila akun ≥ `VESPER_MAX_USERS` kecuali email admin; akun nonaktif 403); `POST /api/auth/verify` {email, code, name?} → akun dibuat bila baru (peran admin bila email di `VESPER_ADMIN_EMAILS`), cookie `vesper_session` (HttpOnly, SameSite=Lax, Secure bila `VESPER_COOKIE_SECURE`, 14 hari); kode salah 5× → hangus; `POST /api/auth/logout`, `GET /api/auth/me`. Admin: `GET /api/admin/users`, `PATCH /api/admin/users/{id}` {role, status} (nonaktif = semua sesinya dicabut; admin tidak bisa menurunkan/menonaktifkan diri sendiri).
- **Ruang kerja (`/api/ws/*`, hanya pemilik; milik orang lain = 404):** `GET/POST /cases`, `POST /cases/from-example` {example_id} (duplikat kasus contoh, versi 1 "duplikat dari …"), `GET/PATCH/DELETE /cases/{id}` (isi versi terakhir + draft; ganti nama; hapus lunak), `GET /cases/{id}/versions`, `GET /cases/{id}/versions/{n}`, `POST /cases/{id}/versions` {case, note, base_version} (versi baru; `base_version` ≠ versi terakhir → 409, mis. tab lain sudah menyimpan; draft dibersihkan), `PUT/DELETE /cases/{id}/draft`. Kasus divalidasi `Case` saat disimpan (422). Kasus contoh `cases/*.json` hanya baca (tidak ada rute tulis). Maks 200 kasus per pengguna.
- **Web:** `lib/session.ts` (mode dari `/api/health`, pengguna, tautan kasus kerja ↔ kasus ruang kerja lewat `openSeq` — setiap `openCase` lain memutus tautan, JSON tersimpan sebagai pembanding "belum disimpan", draft otomatis debounce 3 s, kasus terakhir dibuka lagi setelah muat ulang, 401 → layar masuk). `Login` (email → kode → nama untuk akun baru). Bar atas: titik status + "vN · tersimpan / belum disimpan / melihat vK", **Simpan** (catatan versi opsional; kasus belum tertaut → simpan ke ruang kerja sebagai kasus baru, asal `contoh:<id>` bila dari contoh), menu pengguna (email, peran, Keluar). Layar 0: **Ruang kerja saya** (daftar, Buka, Hapus dengan konfirmasi, riwayat versi kasus terbuka dengan Buka versi lama & Buang perubahan) + **Kasus contoh (baca saja)** dengan Buka / **Duplikat**. Wizard *Buat kasus* / *Buka di mode lengkap* langsung menyimpan ke ruang kerja (asal `wizard`); draft wizard per pengguna.
- **Bukti (17a):** `test_multi.py` (mode lokal tidak berubah; tanpa sesi 401 untuk hitung & data; alur kode, aturan kode — salah 5×, batas permintaan; batas akun & admin; nonaktif mencabut sesi; ruang kerja versi/409/draft/validasi/ganti nama/hapus lunak; pengguna lain tidak bisa membaca/mengubah/menghapus kasus & versi — 404; kasus contoh tanpa rute tulis). Verifikasi browser (API multi, DB sementara, email console): daftar Ani → duplikat K15 → ubah BOR → draft otomatis → simpan v2 dengan catatan → buka v1 → muat ulang memulihkan kasus & draft; keluar → Budi tidak melihat kasus Ani (404); wizard menyimpan ke ruang kerja; mode lokal tetap tanpa login.
- **Antrean hitung berat (Tahap 17b, keputusan pengguna 2026-12-07, semua rekomendasi):** proses anak per job, 1 job aktif per pengguna & maks 20 total, hasil berkunci hash isi + label versi, mode lokal tetap sinkron.
  - **Pekerja:** `tpt_api/multi/jobs.py` — satu dispatcher (thread di proses API, dimulai saat job pertama / status diminta; saat mulai job `running` yatim → gagal "server dimulai ulang") menjalankan job FIFO satu per satu di **proses anak** (`multiprocessing` forkserver di Linux dengan preload `runners`, spawn di Windows; `runners.py` ringan diimpor, engine diimpor di dalam fungsi). **Batal nyata:** job antre → langsung `cancelled`; job berjalan → `cancel_requested`, dispatcher menghentikan proses anak (≤ 0,5 s pemeriksaan + terminate) di tahap mana pun. Batas keras = `time_limit` × 3 + 60 s → dihentikan & gagal. Proses anak melaporkan memori puncak (PeakWorkingSetSize / ru_maxrss).
  - **Kebijakan:** maks 1 job antre/berjalan per pengguna (429), maks 20 total (503), batas waktu MILP dijepit ≤ 120 s (`normalize`), job & hasil lebih tua dari 14 hari dibersihkan.
  - **Jenis job:** `optimize` (OptimizeRequest), `solve` ({case, time_limit}), `scenarios` (ScenarioRequest), `sensitivity` (SensRequest), `exercise_key` ({case_id, part}); hasil = JSON respons endpoint sinkron setara. Di mode multi endpoint sinkron `/api/optimize`, `/api/wizard/solve`, `/api/scenarios`, `/api/sensitivity`, kunci soal Bagian B → 409 (menunjuk `/api/jobs`; antrean tidak bisa dilewati); kunci Bagian A tetap langsung (ringan).
  - **Hasil tersimpan (DB v2: `results`, `jobs`):** kunci = SHA-256 (jenis + payload kanonik setelah dijepit), milik pengguna; isi sama → job langsung `done` + `cached` tanpa hitung; isi berubah → hitung baru. `exercise_key` = publik (dipakai semua pengguna, input dari berkas repo). Label `case_id` + `case_version` dikirim web hanya bila kasus kerja tertaut tanpa perubahan belum disimpan; `GET /api/jobs/latest?case_id&version&kind` → hasil terakhir versi itu (web memuatnya otomatis saat membuka versi: optimasi, skenario, sensitivitas). 17c: penerima berbagi boleh melihat hasil versi yang dibagikan.
  - **API:** `POST /api/jobs` {kind, payload, case_id?, case_version?} → `JobOut` (status queued/running/done/failed/cancelled, posisi antrean, detik, galat, `cached`, `peak_mb`); `GET /api/jobs` (20 terakhir milik sendiri); `GET /api/jobs/{id}`; `POST /api/jobs/{id}/cancel`; `GET /api/jobs/{id}/result` → `JobResult` {kind, data}; job/hasil orang lain = 404.
  - **Web:** `lib/mode.ts` (mode & label versi tanpa impor melingkar), `lib/jobs.ts` (`runHeavy`: mode lokal → endpoint sinkron; multi → kirim job, pantau tiap 1 s, sinyal batal → batalkan job; `useJobs` status aktif). Optimasi (bar atas & layar 10), skenario & sensitivitas (layar 11), Solve wizard (menampilkan posisi antrean), kunci soal B memakai `runHeavy`. Bar atas: `JobIndicator` (`aria-live`: "optimasi: antre #n" / "optimasi: 12 s" / "membatalkan…", tombol Batal).
  - **Memori puncak proses anak (Windows dev, dicatat untuk Tahap 18):** optimasi K15 opsi bawaan lengkap (per mode + penjelasan) **166 MB / 26 s**, Solve K15 171 MB / 6 s; K21 75 / 81 MB; K24 66 / 73 MB; proses API (impor app) ±66 MB. Satu pekerja + API ≈ 240 MB → muat di VPS 1 GB (±600 MB bebas).
  - **Bukti (17b):** `test_jobs.py` (endpoint sinkron 409 di multi; FIFO satu per satu & batas per pengguna; batal job berjalan < 10 s & job antre; job gagal; job & hasil orang lain 404; hasil dipakai ulang untuk isi/versi sama, tidak untuk isi berubah atau pengguna lain; kunci soal publik). Verifikasi browser (API multi): pengguna kedua (skrip) mengoptimasi K15 27 s → pengguna browser antre #1, hitung biasa tetap jalan; job browser berjalan 6 s → Batal → `cancelled` dalam 1,5 s; hasil versi 1 dimuat otomatis saat membuka ulang kasus; mode lokal tetap `/api/optimize` sinkron.
- **Berbagi, keamanan dasar, ekspor, log (Tahap 17c, keputusan pengguna 2026-12-07, semua rekomendasi):** berbagi ke email pengguna terdaftar, tanpa penanda kehadiran, batas sedang, log peristiwa penting 90 hari.
  - **Berbagi baca-saja (DB v3 `shares`):** pemilik `POST /api/ws/cases/{id}/shares` {email, can_duplicate} (pengguna harus terdaftar & aktif, bukan diri sendiri; ulang = ubah izin), `GET …/shares`, `DELETE …/shares/{user_id}` (cabut = langsung hilang); `GET /api/ws/shared` (dibagikan ke saya, dengan nama pemilik). Penerima (`role: viewer`) membaca versi terakhir, riwayat & isi versi, dan hasil tersimpan versi itu (`/api/jobs/latest` memakai hasil milik pemilik); draft pemilik tidak terlihat; semua rute ubah (simpan versi, draft, ganti nama, hapus, kelola berbagi) = 404; job penerima tetap pribadi (tidak bisa dilabeli kasus orang lain). `POST /api/ws/cases/{id}/duplicate` (pemilik, atau penerima bila `can_duplicate`) → kasus baru asal `salinan:<id>`. Kasus dihapus → berbagi dihapus. Kehadiran "dibuka juga oleh …" tidak dibuat (hanya pemilik yang mengubah).
  - **Keamanan dasar (`tpt_api/multi/security.py`, middleware ASGI terluar):** batas isi permintaan — import (`/api/template/import|resolve`, `/api/cases/validate`) 5 MB, lainnya 10 MB → 413 (isi kebesaran ≤ 64 MB dibuang dulu agar klien menerima 413, bukan koneksi putus); batas laju di memori per IP (mode multi) 240/menit untuk `/api/*` (sejak 18b: per sesi masuk + plafon 1200/menit per IP), 20/menit untuk `request-code`/`verify` → 429 + `Retry-After` (IP dari `X-Forwarded-For` hanya bila `VESPER_TRUST_PROXY=1`, mis. di belakang Caddy); header `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Permissions-Policy`, `Content-Security-Policy` (`default-src 'self'`, skrip hanya berkas sendiri, style inline diizinkan; tidak untuk `/docs`), `Strict-Transport-Security` bila `VESPER_COOKIE_SECURE`; galat tak tertangani → 500 generik (detail di log server); galat pekerja non-data → pesan generik. Skrip tema `index.html` dipindah ke `public/theme-init.js` agar lolos CSP. Sesi tetap kedaluwarsa absolut 14 hari; sesi & kode kedaluwarsa dibersihkan. Batas ukuran & header juga berlaku di mode lokal; batas laju hanya mode multi.
  - **Log aktivitas (DB v3 `audit_log`, `audit.py`):** daftar, masuk, keluar, kasus.buat/hapus/ganti_nama, versi.simpan, berbagi.tambah/cabut, job.kirim/batal, admin.ubah_pengguna, data.ekspor, akun.hapus — waktu, pengguna, email, sasaran, detail, IP; disimpan 90 hari. Admin: `GET /api/admin/audit?limit&action`.
  - **Akun sendiri (`account.py`):** `GET /api/me/export` → arsip JSON (`vesper-export-1`: akun, semua kasus termasuk yang dihapus lunak dengan semua versi & draft & daftar berbagi, riwayat job tanpa isi hasil) sebagai unduhan; `DELETE /api/me` {confirm_email} → hapus permanen akun + kasus, versi, draft, berbagi, job, hasil (log aktivitas tetap mencatat email & waktunya).
  - **Web:** bar atas penerima: "dibagikan oleh X · baca saja · vN" + **Duplikat** (nonaktif bila tidak diizinkan) menggantikan Simpan; menu pengguna: **Ekspor data saya (JSON)**, **Hapus akun…** (ketik ulang email), Keluar. Layar 0: kolom *Dibagikan* + tombol **Bagikan** per kasus (panel: email, "boleh duplikat", daftar penerima, Cabut), bagian **Dibagikan ke saya** (Buka baca-saja, Duplikat bila diizinkan), riwayat versi untuk penerima dengan catatan baca-saja, panel **Admin** (pengguna: aktif/nonaktif, peran; log aktivitas 200 terakhir dengan saringan aksi).
  - **Bukti (17c) & DoD Tahap 17:** `test_share.py` (berbagi baca-saja + semua rute ubah 404 untuk penerima + duplikat sesuai izin + cabut = hilang; penerima melihat hasil pemilik, job tetap pribadi; ekspor, log admin, hapus akun; 413/429/header; mode lokal: header & batas ukuran tanpa batas laju; **uji paralel**: pemilik menyimpan versi & mengoptimasi sementara penerima membaca + menghitung terus dan pengguna ketiga mengoptimasi — tanpa galat, job berurutan, penerima melihat versi baru). Bersama `test_multi.py` & `test_jobs.py`: otorisasi lengkap. Verifikasi browser (API multi): pemilik (skrip) membagikan K15 & mengoptimasi → penerima di browser membuka baca-saja (Duplikat nonaktif, hitung jalan), hasil optimasi pemilik dimuat; cabut → bagian hilang; upload > 5 MB → 413 berpesan; header keamanan; panel admin + log; build lama dengan skrip inline diblokir CSP (bukti CSP aktif).
- **Kebutuhan untuk Tahap 18 (deploy VPS):**
  - **Proses:** satu uvicorn tanpa reload (1 worker — penghitung batas laju & dispatcher antrean ada di memori proses ini) + proses anak pekerja saat job berjalan (Linux: forkserver). Memori: API ±66 MB + satu job puncak ±170 MB (optimasi/Solve K15) ≈ 240 MB; swap 1–2 GB sebagai cadangan.
  - **Env rahasia (berkas env di luar repo, mis. `/etc/vesper.env`, izin 600):** `VESPER_MODE=multi`, `VESPER_DB` (mis. `/var/lib/vesper/vesper.db`), `VESPER_SECRET` (acak ≥ 32 byte), `VESPER_ADMIN_EMAILS`, `VESPER_MAX_USERS`, `VESPER_COOKIE_SECURE=1`, `VESPER_TRUST_PROXY=1` (di belakang Caddy), `VESPER_SMTP_HOST/PORT/USER/PASSWORD/FROM/TLS` (kode masuk; pengiriman SMTP sungguhan belum diuji — uji di Tahap 18).
  - **Database:** satu berkas SQLite (WAL: juga `-wal`, `-shm`); cadangan terjadwal dengan `sqlite3 vesper.db ".backup …"` (aman saat berjalan), simpan beberapa generasi; migrasi otomatis saat start (`user_version`).
  - **Akses publik:** Cloudflare Tunnel (keputusan 18a; HTTPS di Cloudflare) → uvicorn `127.0.0.1:6969`; IP pengguna dari `CF-Connecting-IP`; `/docs` dimatikan (`VESPER_DOCS=0`).
  - **Log:** galat & kode email console (bila tanpa SMTP) di log uvicorn → journald/rotasi.
- **Paket rilis & konfigurasi server (Tahap 18a, keputusan pengguna 2026-12-07):** arsip rilis + scp (server tanpa git/Node; build web di mesin dev); Python 3.13 dipasang uv; akses publik lewat **Cloudflare Tunnel** yang sudah ada di VPS (dikelola dashboard; pilihan awal Nginx + certbot diganti setelah pengguna menyebut tunnel) **langsung ke uvicorn port 6969** — tanpa Nginx/certbot, tanpa port masuk 80/443; uji Linux pertama di VPS (18b) karena WSL/Docker tidak ada di mesin dev; 18b dijalankan dari PC lain pengguna lewat sesi remote control (arsip rilis membawa README); cadangan harian lokal 14 generasi + unduh manual ke mesin dev.
  - **Rilis:** `tools/release.ps1` (check.ps1 lengkap, atau `-SkipCheck` = build web saja) → `release/vesper-<yyyyMMdd-HHmm>-<commit>[-dirty].tar.gz` (±1 MB; `release/` di-gitignore) berisi `engine/` (pyproject, uv.lock, README, src, tests), `web/dist`, `cases/*.json`, `deploy/`, `VERSION`; berkas deploy dipaksa LF.
  - **Susunan server:** `/opt/vesper/releases/<versi>` (venv per rilis lewat `uv sync --frozen --no-dev --python 3.13`, Python terkelola di `/opt/vesper/python`, cache uv `/opt/vesper/.cache/uv`), symlink `/opt/vesper/current` (diganti atomik), `/opt/vesper/previous`; data `/var/lib/vesper` (750, DB 600) + `backup/`; `/etc/vesper.env` (root:vesper 640); hostname tunnel → `http://localhost:6969` (Cloudflare: Always Use HTTPS hidup, Rocket Loader & Email Address Obfuscation mati agar lolos CSP).
  - **Berkas `deploy/`:** `vesper.service` (user `vesper`, `EnvironmentFile`, uvicorn 1 worker `127.0.0.1:${VESPER_PORT}` (6969) `--no-proxy-headers`, `Restart=on-failure`, `MemoryHigh=600M`/`MemoryMax=850M`, `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict` + `ReadWritePaths=/var/lib/vesper`, `ProtectHome`), `vesper-backup.service` + `.timer` (harian 02.30, `Persistent`), `vesper.env.example` (semua `VESPER_*` berpenjelasan; rahasia kosong), `common.sh`, `install.sh` (pertama kali, idempoten: paket, user, direktori, uv, env + `VESPER_SECRET` acak + `VESPER_PORT`, cek port 6969 bebas, systemd, opsi `--admin-user`/`--with-ufw` (tolak semua masuk kecuali OpenSSH), lalu `update.sh`), `update.sh` (ekstrak, `uv sync`, uji impor, cadangan `pra-update`, ganti symlink, restart, cek `/api/health` mode multi; gagal → kembali otomatis; simpan 3 rilis), `rollback.sh`, `backup.sh` (API backup SQLite + `integrity_check` + gzip; 14 harian, label lain 30 hari), `restore.sh` (cek integritas & versi skema, cadangan `pra-pulih`, ganti DB), `smoke.sh` + `memcheck.py` (uji asap Linux: test antrean/multi-user/berbagi dengan pytest sementara + memori puncak per job di konteks pekerja forkserver). `tools/fetch-backup.ps1` mengunduh cadangan terbaru (user SSH anggota grup `vesper`).
  - **Perubahan kode:** `VESPER_DOCS=0` mematikan `/docs`, `/redoc`, `/openapi.json`; `VESPER_CLIENT_IP_HEADER` (deploy: `cf-connecting-ip`) — IP pengguna dari header itu hanya bila koneksi dari 127.0.0.1/::1 (cloudflared lokal), sehingga tiap pengguna punya jatah batas laju sendiri (tanpa ini semua berbagi jatah 127.0.0.1); IP dari `X-Forwarded-For` (bila `VESPER_TRUST_PROXY=1`, proxy lain) = entri terakhir; test konteks pekerja (forkserver di Linux, spawn di Windows) & pengukur memori.
  - **Bukti (18a):** `bash -n` semua skrip; parser PowerShell untuk skrip rilis; rilis dibuat dengan satu perintah dan diperiksa dengan GNU tar (VERSION, LF, tanpa venv/DB); simulasi pemasangan dari arsip di mesin dev: `uv sync --frozen --no-dev`, impor aplikasi, 20 test antrean/multi-user/berbagi lulus dari direktori rilis, `memcheck.py` (spawn: optimasi K15 177 MB / 26 s, Solve K15 185 MB, K21 87–95 MB, K24 79–86 MB, API 72 MB). Belum diuji di Linux/VPS: systemd, Cloudflare Tunnel, forkserver, skrip bash — Tahap 18b.
- **Uji VPS & penutupan Tahap 18 (18b, 2026-12-07; dijalankan pengguna dari PC lain lewat remote control):** rilis `20261207-1714-a4b440f` di Ubuntu 24.04.5, 1 vCPU, RAM 961 MB — VPS dipakai bersama layanan lain (web server, container, dua tunnel cloudflared), RAM tersedia sebelum Vesper ±430–460 MB; swap total 2 GB (partisi yang ada + swapfile 1 GB).
  - **Status:** skrip server lulus **tanpa perubahan** di Linux (`install.sh --admin-user` ±40 s; tanpa `--with-ufw` karena ufw pemilik sudah aktif; disk ±220 MB: Python 109 MB, cache uv 98 MB, rilis 14 MB); `/etc/vesper.env` + SMTP transaksional sungguhan (587 STARTTLS); Public Hostname: tipe **HTTPS → 502** (log "Invalid HTTP request received"), **HTTP** benar; `smoke.sh` 78 s (21 test, konteks pekerja forkserver); uji fungsi lewat `https://<hostname>` (kode masuk via email, duplikat, simpan versi, optimasi lewat antrean, batal, berbagi → baca-saja → cabut, IP asli di log aktivitas); keamanan dari luar (HSTS, CSP, nosniff, XFO DENY, Referrer/Permissions-Policy, cookie HttpOnly, `/docs` `/redoc` `/openapi.json` 404, 6 MB → 413, 429 tepat setelah 20/menit di `verify` + `Retry-After`, port 6969 tertutup dari luar); uji beban ringan tanpa OOM/throttling (`memory.events` high/max/oom_kill = 0), layanan tidak restart. **Latihan operasional** (cadangan → salinan uji, update/rollback, restart saat job, reboot) tidak dijalankan atas keputusan pemilik — prosedurnya di README.
  - **Memori & waktu (Linux, forkserver, `memcheck.py`):** K15 optimasi 27,8 s · 186,8 MB, Solve 7,4 s · 192,9 MB; K21 4,6 s · 85,3 MB / 1,5 s · 91,8 MB; K24 2,6 s · 77,7 MB / 1,2 s · 84,0 MB. API 72 MB awal, ±100–120 MB setelah dipakai. Cgroup `vesper` puncak 302 MB (API + optimasi K15), swap 0. Optimasi K15 dari web: MILP 25,3 s, Optimal, gap 0,081 %. `/api/calculate` K15 lewat tunnel 705 ms (permintaan 117 KB, jawaban 136 KB).
  - **Uji beban (satu IP lewat tunnel; 10 sesi + akun kedua di UI; maks 2 job serentak):** berjeda ±176 permintaan/menit — 528 permintaan semua 200, p95 0,8–1,1 s; jenuh ±790/menit — 30 % 429 (batas per IP saat itu), p95 ≤ 2,0 s. Antrean: job menunggu 21 s di posisi 1, hasil cache 0 s, job K15 27–29 s · puncak 178,5 MB. VPS: cgroup maks 275 MB, RAM tersedia minimum 242 MB, swap tidak bertambah, load1 maks 1,44.
  - **Perbaikan sesudah 18b (rekomendasi laporan 18b, diterapkan):** batas laju **per sesi** untuk permintaan bercookie sesi (240/menit; kunci = hash token) dengan **plafon 1200/menit per IP** (cookie palsu yang diganti-ganti tetap tertahan) — satu kelas di balik satu NAT/Wi-Fi tidak lagi berbagi satu jatah; belum masuk tetap 240/menit per IP; kode masuk tetap 20/menit per IP (melindungi kuota email; brute force sudah dibatasi per email: 3 kode/15 menit, 5 percobaan/kode) — kelas 30 orang masuk bertahap ±2 menit. `update.sh --force` menolak rilis yang sedang aktif (sebelumnya menghapus folder rilis aktif, tempat skrip itu sendiri berjalan). Panel Bagikan memuat ulang penerima dari server setelah Cabut (di balik tunnel jawaban 204 tercatat gagal di browser walau server sudah mencabut; tidak terulang lokal — kini galat hanya ditampilkan bila penerima masih ada). Beranda tidak lagi menampilkan "API tidak aktif" selagi daftar kasus dimuat. README: tiga path Windows berisi karakter kontrol (salah tulis 18a) diperbaiki; Service HTTP, Web Analytics, `sudo`/cwd, timer = waktu server (UTC → 09.30 WIB), peran admin saat masuk, `rollback.sh` ≥ 2 rilis, tabel gejala, uji pulih ke salinan; komentar memori `vesper.service`.
  - **Cukup didokumentasikan:** peran dari `VESPER_ADMIN_EMAILS` diterapkan saat masuk dan tidak pernah menurunkan (turunkan lewat panel Admin); log akses uvicorn mencatat 127.0.0.1 (cloudflared) — IP asli ada di log aktivitas; anggota grup `vesper` membaca cadangan dan `/etc/vesper.env` (sengaja: cadangan sudah memuat seluruh data, user itu juga punya sudo); `systemctl status cloudflared` mencetak token tunnel → `systemctl is-active`.
  - **Belum diuji:** latihan operasional di atas, antrean dengan 3–4 pengguna serentak (baru 2 akun), atribut cookie `Secure` diamati langsung (diset dari kode & `VESPER_COOKIE_SECURE=1`).

## 10. Data referensi

Semua file di bawah ada di `referensi/<kasus>/` (di luar git — milik kelompok lain).

| Kasus | File | Peran |
|---|---|---|
| **K15 — KI Batam** (2024) | `TPT_Kelompok 15 Revisi 02-Januari-2025.xlsx`, laporan & PPT K15 | **kasus utama**: contoh data UI + golden test |
| K21 — KEK Gresik (2023) | `KELOMPOK 21_…_Perhitungan.xlsx`, laporan, PPT | **uji kedua (Tahap 12b)**: `cases/k21-gresik.json` lewat template standar (`tools/extract_k21.py`); audit A35–A48 (§11.2); sumber ide trestle vs keruk, objektif NPV, catatan kelas |
| K24 — KEK Palu (Primo, 2024) | `Perencanaan Transportasi Laut Kelompok 24 (2).xlsx`, PPT PRIMO | **uji ketiga (Tahap 12c)**: `cases/k24-palu.json` lewat template standar (`tools/extract_k24.py`, sheet `Model Hitung Baru`); audit A49–A66 (§11.3); sumber generalisasi payload volume, batas berat petikemas per kapal, eskalasi biaya pelayaran, tarif per pelabuhan |
| K7 — Impor jagung hub-spoke | `K7_TPT SOLVER (1).xlsx` | **varian lain** (hub & feeder + penjadwalan harian) → di luar cakupan awal |

---

## 11. Temuan audit Excel K15 & keputusan

Semua temuan sudah diputuskan (tabel keputusan di bawah). Engine v2 **hanya** mengimplementasikan versi terkoreksi; tidak ada flag kompatibel Excel.

| # | Lokasi | Temuan | Dampak |
|---|---|---|---|
| A1 | `Model!M208` dst. | `F_max = ROUNDUP(365/RTD)` — seharusnya ROUNDDOWN | jumlah kapal bisa kurang 1 |
| A2 | `Model!M89`, `M91` (cabang non-PK) | `N48/$DD19*$CI15` → waktu muat **dikali** jumlah alat, bukan dibagi | port time GC/CC outbound di KEK membengkak (×16 untuk 4 alat) |
| A3 | `Model!M82` | waktu muat di pelabuhan asal memakai jumlah alat KEK (`CI8`) × produktivitas pelabuhan | tergantung arti "produktivitas pelabuhan" (per alat atau total?) |
| A4 | `Proyeksi Muatan!H12…`, `O14…` | cek batas maks memakai sel tetap (`$G$12`, `$I$13`) bukan nilai tahun sebelumnya | batas maks tidak bekerja benar (kebetulan tidak terlampaui) |
| A5 | `Data Kapal!L` | V ballast = 130 % Vs | sea time balik terlalu cepat? |
| A6 | `Model!M247/M273` | BBM ME dihitung sebagai HSD, AE sebagai MFO | biasanya kebalikannya |
| A7 | `Model!K404` | unit cost membagi biaya dengan muatan campuran ton & TEU (penyebut `N13` = Σ muatan setara ton: TEU × ton/TEU, `AN79:AN89`) → satu angka Rp/ton untuk semua flow | unit cost tidak sebanding antar tahun |
| A8 | `Muatan!AD`, `Data Kapal!N` | payload 85 % DWT di satu tempat, 90 % di tempat lain | konsistensi |
| A9 | `Model!M247`, `M260` | BBM dihitung dari `F_max × N_ship` voyage (AETOS th-1: 65 × 2 = 130), bukan frekuensi aktual (92) | biaya BBM ±40 % lebih tinggi |
| A10 | `Model!CI8:CI17` | jumlah alat/tambatan di-XLOOKUP dengan **nama alat** ("Alat 7") ke tabel rentang LOA → selalu 4 | aturan LOA→alat tidak pernah aktif |
| A11 | `Biaya Pelabuhan!E71:E128` | biaya pelabuhan berupa **nilai statis** (tidak ikut berubah saat kapal diganti) dan dihitung dengan voyage maks per kapal (65), bukan frekuensi aktual (92) | optimasi Evolver tidak "melihat" biaya pelabuhan; in.damai th-1 dihitung 65 call, seharusnya 92 (kurang ±30 %) |
| A12 | `Proyeksi Muatan!G20:Z24`, `J5…`, `Model!N9` | pembulatan TEU tidak seragam: tahun-1 `ROUNDDOWN` (G20), tahun lain `ROUNDUP`; TEU inbound (fantasi) dibulatkan lalu **dikompounding**; outbound TEU tidak dibulatkan (224.972,8 TEU) | out.damai th-1 kurang 1 TEU; in.fantasi naik ≤ 6 TEU sebelum batas (ditemukan Tahap 4) |
| A13 | `Model!M350:AF359` | lama konsumsi = `ROUNDUP(payload / (D/365))` — memakai payload (bukan muatan per call aktual) dan dibulatkan ke hari | lama konsumsi naik ≤ 1 hari (dwelling time penyimpanan, Tahap 7) (ditemukan Tahap 5) |
| A14 | `Biaya Pelabuhan!E71:AF142` | pilihan tarif membandingkan label `"Dalam Negeri"`/`"Luar Negeri"` dengan `"Dalam"`/`"Luar"` → tidak pernah sama, semua pelabuhan kena tarif **dalam negeri**; baris pandu out.adi (`E93:AF93`) kolomnya terbalik sehingga hanya itu yang memakai tarif luar negeri; tarif labuh luar negeri kelas utama kosong | biaya pelabuhan luar negeri (Visakhapatnam, Melbourne, Bangkok, Kobe, Chennai) jauh terlalu rendah (ditemukan Tahap 6) |
| A15 | `Biaya Pelabuhan!E84…E133` | pandu & tunda dihitung 1 gerakan per call; biaya tetap tunda **tidak dikali frekuensi** (urutan operasi `tetap + var·GT·F`); tambat dikali seluruh port time per call (bongkar muat KEK + asal + AT/WT/IT) | pandu/tunda kurang ±½, tambat bergantung port time KEK yang tidak relevan (ditemukan Tahap 6) |
| A16 | `Model!M106:AF115` | cek label `"CC"` berth-days memakai referensi relatif (`L107` → bergeser ke sel tahun) sehingga mulai tahun ke-2 jetty CC dibagi **300 m** (unit MP), baris pertama memakai `$L$106` absolut; rumus aslinya `LOA / 40 m` membuat satu tanker 174 m menempati ±4,4 jetty | berth-days & BOR jetty CC terlalu rendah (ditemukan Tahap 7a) |
| A17 | `Model!M68:AF91` | ship-days KEK hanya waktu bongkar muat; idle time di tambatan tidak dihitung | berth-days & BOR sedikit terlalu rendah (ditemukan Tahap 7a) |
| A18 | `Fasilitas Daratan!F14:Y16`, `F132`, `F173:F175`, `F224:F225` | dwelling time = `AVERAGE` lama konsumsi 20 tahun **termasuk tahun tanpa muatan** (CPO 0,8 hr padahal 1,5–1,9 hr saat aktif); in.fantasi per tahun kecuali `F13`, `J13`, `O13` = MAX blok tahun 1–5 / 6–10 / 11–20 | penyimpanan curah cair & kering terlalu kecil; luas CY & gudang tumbuh dengan demand sehingga lebih besar di akhir horizon (ditemukan Tahap 7b) |
| A19 | `Fasilitas Daratan!F69:Y115` | RTG dihitung per tenant dan per full/kosong, masing-masing `ROUNDUP`, produktivitas di-hardcode beda per tenant (in.fantasi 4, out.damai 8 full / 12 kosong, lainnya 5 TEU/jam) | jumlah RTG th-1 12 vs 22 (ditemukan Tahap 7b) |
| A20 | `Fasilitas Daratan!F226:F227` | densitas CPO & RBD olein di tangki = 0,9 tetap, tidak memakai data `Muatan` (0,909; 0,91) | volume tangki ±1 % terlalu besar (ditemukan Tahap 7b) |
| A21 | `Fasilitas Perairan!C4:C6`, `K18`; `Trestle!C50`, `C59` | satu kapal penentu = LOA terbesar (ALS CERES), B & T diambil dari kapal itu, untuk kedua terminal dan 20 tahun; tanker THEA di jetty CC (T 14,918 m) lebih dalam | kedalaman CC 21,3 m, seharusnya 22,4 m; trestle CC 500 m, seharusnya 541 m; tahun-tahun awal ikut kapal terbesar 20 th (ditemukan Tahap 8a) |
| A22 | `Fasilitas Perairan!G18`, `G58`, `K14` | Wa kecepatan = 0,1 · Vs (knot) dari baris "cepat" padahal kelas kecepatan sedang (`L6`); Wa dasar laut 0,1 B walau h = 1,5 T; alur 1 jalur hanya satu Wb | lebar alur 2 jalur 415,9 m, seharusnya 402,3 m (ditemukan Tahap 8a) |
| A23 | `Fasilitas Perairan!K37` | luas kolam putar dari diameter 1,5 LOA padahal asumsinya kapal dibantu tunda (diameter 2 LOA, `K35`) | luas 114.909 m², seharusnya 204.282 m² (ditemukan Tahap 8a) |
| A24 | `Trestle!C70`, `C79`, `C73`, `C82`, `C30`, `C105:N107` | opsi trestle + keruk: lebar trestle MP & jetty 50 m (trestle penuh 40 m & 1,5 m); kedalaman ujung trestle sel tetap 10 m, bukan dari batimetri; kolam keruk jetty 40 m × 1,5 B kapal MP | biaya opsi campuran Rp 602,3 M, seharusnya Rp 339,0 M → lebih murah daripada trestle penuh (ditemukan Tahap 8a) |
| A25 | `Fasilitas Daratan!F118:F125`, `F156:F163`, `F208:F217` | truk: produktivitas box/jam ÷ 60 dipakai sebagai menit, jarak sekali jalan, waktu di dermaga dihitung dua kali, jarak = trestle opsi keruk 250 m, jumlah untuk satu alat tetap 20 th, tidak masuk investasi | truk PK 6, seharusnya 33–132; GC 6 → 24; CK 0 → 24 (ditemukan Tahap 8a) |
| A26 | `Investasi!N..AG` (SUM per fase), `Model!K369:AF395`, `Investasi!C13` | pengadaan per fase di kolom th 0/5/10 dengan jendela tak seragam: dermaga MP di th −1 untuk penambahan th 0–6, 7–11, 11–21 (th 11 dihitung dua kali), jetty CC dan kolom batas silo/pipa terhitung dua kali; masa konstruksi `C13` tidak dirujuk | dermaga & trestle setahun terlalu awal; potensi hitung ganda bila kebutuhan naik di tahun batas (K15 tanpa dampak nilai) (ditemukan Tahap 8b) |
| A27 | `Investasi!C15`, `C21` | eskalasi harga infra & alat (1 %/th) tidak dirujuk sel mana pun | investasi tahap menengah/panjang memakai harga tahun dasar (ditemukan Tahap 8b) |
| A28 | `Investasi!N78` | luas GC = baris **penambahan** `Fasilitas Daratan!F193:F195`, lalu diselisihkan lagi (penambahan negatif) | investasi gudang GC Rp 4,5 M, seharusnya Rp 55,0 M (ditemukan Tahap 8b) |
| A29 | `Trestle!C92:N110`, `Model!K395` | trestle penuh kedua terminal seluruhnya di th −1 (jetty CC baru dipakai th-13); `K395` hanya mengambil bagian th −1 opsi terpilih (fase keruk th 5 & 10 hilang); "PV" dan "Total PV" tidak didiskon | perbandingan opsi perairan tidak memakai nilai waktu uang; trestle CC 13 th terlalu awal (ditemukan Tahap 8b) |
| A30 | `Fasilitas Daratan!F239:F240` | panjang pipa CC = trestle opsi keruk 250 m (`Trestle!C69`) + LOA × jetty walau rencana trestle penuh | pipa 4,6 → 7,5 M (ditemukan Tahap 8b) |
| A31 | `Model!K400`, `K403:AD403`, `K408` | investasi th −1 & th 0 (Rp 1.754 M) dibagi rata 20 th **tanpa bunga** dan ditambahkan ke tiap tahun; investasi tahap th 5/10 masuk nominal di tahun bangun; "Total Cost Keseluruhan" = jumlah nominal tanpa diskonto — workbook tidak punya NPV | total cost & unit cost tidak memperhitungkan nilai waktu uang; perlakuan investasi awal dan tahap berbeda (ditemukan Tahap 8c) |
| A32 | `Model!K399` | `SUM(K387, K395, K376:K377, K381:K383, K391, K370:K373, …)` melewatkan `K384` (investasi tangki CC) | tangki Rp 42 M di th 10 tidak masuk total cost (ditemukan Tahap 8c) |
| A33 | `Model!K405:K409` | anuitas = PMT(r, 20, Σ PV unit cost): tiap tahun berbobot sama tanpa melihat volume (flow yang baru aktif di tengah horizon ikut dirata-rata dengan tahun kosong); `K409` = anuitas × muatan tidak mengembalikan total biaya | anuitas bukan harga per satuan yang menutup biaya (ditemukan Tahap 8c) |
| A34 | `Rangkuman!DW2:EE24` | blok "Perhitungan Investasi" menaut ke workbook eksternal `[3]` dan mengalikan kolom `$CU` (bukan harga `DY`), PV dengan 10 % tetap di th 5/10 | angka rangkuman investasi tidak bermakna (Rp 19,16 / 26,55); tidak dirujuk Model (ditemukan Tahap 8c, hanya dicatat) |

Verifikasi: dengan rumus di atas (termasuk A1, A9, A10), rantai AETOS tahun-1 rute Badas mereproduksi `Model!M338` = Rp 734,3 M persis — lihat tab 3 blueprint.

### Keputusan (2026-11-21)
| # | Keputusan | Perilaku engine v2 |
|---|---|---|
| A1 | **ROUNDDOWN** | `F_max = ⌊CD / RTD⌋` |
| A2 | **dibagi** jumlah alat | `t = q / (prod · nEq) / 24` untuk semua bentuk muatan |
| A9 | **frekuensi aktual** | BBM dihitung dari `F` voyage, bukan `F_max · N_ship` |
| A10 | **dari LOA** | `nEq` = tabel rentang LOA kapal terpilih |
| A3 | **input per pelabuhan** | tiap pelabuhan memilih mode produktivitas: *total per kapal* atau *per alat × jumlah alat* |
| A4 | **diperbaiki** (jelas bug) | batas maks dicek terhadap nilai tahun sebelumnya: `min(Dmax, D[t−1]·(1+g))` |
| A5 | **parameter, default 100 %** | `V_ballast = rasio · Vs`, rasio global bisa dioverride per kapal |
| A6 | **ME & AE = HSD, sebagai parameter** | jenis BBM per mesin bisa dipilih; default keduanya HSD |
| A7 | **dipisah per satuan** | unit cost Rp/ton dan Rp/TEU terpisah; objektif default NPV total cost |
| A8 | **dua parameter** (default saya, bisa diubah) | α payload = 85 % DWT; α batas berat per TEU = 90 % DWT |
| A11 | **dihitung dari tarif × frekuensi aktual** (sejalan A9) | jasa labuh/pandu/tambat/tunda/B-M dari `tariffs` × `F`; TERSUS KEK tanpa jasa kepelabuhanan (`kek_site.port_charges = "none"`) |
| A12 | **⌈·⌉ sekali** (jelas bug, sejalan rumus §5.1) | proyeksi kontinu dalam satuan flow; `D_TEU = ⌈D_ton/tonPerTEU⌉` atau `⌈D⌉` di semua tahun |
| A13 | **ikut rumus §5.3** (q / (D/365), kontinu) | pembulatan hari, bila perlu, diputuskan di penyimpanan (Tahap 7) |
| A14 | **tarif sesuai jenis pelabuhan** (jelas bug) | luar negeri = kolom USD × kurs, dalam negeri = kolom Rp; satu rumus untuk semua komponen |
| A15 | **2 gerakan, tambat ⌈tPortExt⌉ etmal, tunda tetap per call** (keputusan pengguna 2026-11-22) | pandu & tunda × 2 (masuk + keluar); tambat dari lama sandar di pelabuhan itu dibulatkan ke etmal; B/M tetap masuk shipping cost |
| A16 | **jetty: satu kapal satu jetty** (keputusan pengguna 2026-11-23) | berth-days jetty = ⌈shipDays⌉; faktor LOA/L_unit hanya untuk dermaga menerus (`berth_layout`) |
| A17 | **shipDays = F · (tPortKEK + IT)** (keputusan pengguna 2026-11-23) | AT (approach) dan WT (menunggu di luar) tidak menempati tambatan |
| A18 | **dwell per tahun = lama konsumsi tahun itu** (2026-11-23, opsi rekomendasi) | stok = satu pengapalan; luas mengikuti muatan per call |
| A19 | **satu armada alat lapangan per bentuk muatan** (2026-11-23, opsi rekomendasi) | `⌈Σ Q / kapasitas⌉`, satu produktivitas per jenis alat (RTG 5 TEU/jam) |
| A20 | **densitas dari data komoditas** (jelas bug) | `commodities[].density_t_m3` |
| A21 | **per terminal, per tahun** (keputusan pengguna 2026-11-24) | LOA, B, T maks kumulatif kapal rencana per terminal; `site` untuk alur & kolam putar; desain = kebutuhan akhir horizon |
| A22 | **baris tabel PIANC sesuai kondisi** (jelas bug) | Wa kecepatan dari `ship_speed_class`; Wa dasar laut & kedalaman 0 bila h ≥ 1,5 T; 1 jalur `Wm + ΣWa + 2Wb` |
| A23 | **diameter kolam putar sesuai kapal tunda** (jelas bug) | luas `π(D/2)²`, D = 2 LOA (tunda) / 4 LOA |
| A24 | **lebar trestle per terminal, kedalaman ujung dari batimetri, kolam jetty dari kapal CC** (jelas bug) | satu lebar trestle per terminal untuk semua opsi; kolam jetty 1,175 LOA × 1,5 B kapal penentu CC |
| A25 | **truk per alat × alat B/M aktif** (keputusan pengguna 2026-11-24) | siklus menit pergi-pulang, jarak = trestle desain, tidak pernah turun; investasi truk di Tahap 8b |
| A26 | **tahun bangun = awal tahap (atau tahun pakai) − masa konstruksi** (keputusan pengguna 2026-11-27) | jendela tahap `horizon.phases` seragam untuk semua komponen; `plans[].staging` per tahap (default) atau saat dibutuhkan |
| A27 | **opsi, default mati** (keputusan pengguna 2026-11-27) | `params.apply_escalation`; harga tahun bangun = harga dasar × (1 + e)^t |
| A28 | **luas terpasang** (jelas bug) | investasi GC = penambahan luas GC terpasang × harga lapangan GC |
| A29 | **trestle bersama tambatan pertama, keruk per tambatan, PV didiskon** (keputusan pengguna 2026-11-27) | trestle penuh per terminal di tahun bangun tambatan pertamanya; keruk kolam tambat ikut penambahan tambatan sampai kedalaman akhir; PV ke th 0 dengan I9 |
| A30 | **trestle desain opsi rencana** (jelas bug) | pipa = trestle desain terminal CC + LOA × jetty, per flow sejak aktif |
| A31 | **anuitas modal per kategori, nilai sisa implisit, O&M parameter, NPV th 0** (keputusan pengguna 2026-11-27) | `agg.capital` = I · (1 + r)^(L − 1) · CRF(r, umur) sejak tahun pakai; O&M % investasi terpasang (bawaan 0); `obj.npv` = Σ TC / (1 + r)^t |
| A32 | **semua item investasi** (jelas bug) | beban modal dari setiap item `invest.*`, termasuk tangki |
| A33 | **anuitas cara K15 + levelized** (keputusan pengguna 2026-11-27) | `agg.annuity` = PMT(r, T, Σ PV_UC) tetap dilaporkan; `agg.lcu` = Σ PV biaya / Σ PV muatan per flow & kelompok |
| A34 | **dicatat saja** | engine tidak memakai sheet `Rangkuman`; layar 11 menyusun rangkuman dari hasil engine |
| A7 (Tahap 8c) | **alokasi berbasis pemakaian, menganggur dipisah** (keputusan pengguna 2026-11-27) | §5.9 grup pemakaian; UC per flow, Rp/ton, Rp/TEU |

**Data kasus:** celah data & asumsi ekstraksi K15 (batimetri, dermaga eksisting, mode produktivitas pelabuhan, batas LOA, kapasitas TEU, dll.) dicatat di `cases/k15-batam.json → assumptions`, bukan di dokumen ini.

**Konsekuensi untuk golden test:** angka K15 yang terdampak A1–A3, A5–A7, A9–A33 (port time, RTD, jumlah kapal, BBM, biaya pelabuhan, pembulatan TEU, lama konsumsi, berth-days, BOR, penyimpanan, RTG, perairan, truk, jadwal & nilai investasi, total cost, unit cost, anuitas, NPV) tidak akan sama dengan Excel. Bagian itu dites dengan hitungan tangan; laporan validasi mencatat selisih per flow vs Excel beserta penyebabnya (Tahap 5: `tools/diff_k15.py`).

### 11.2 Temuan audit Excel K21 (Tahap 12b)
Workbook `KELOMPOK 21_…_Perhitungan.xlsx`, sheet `Model` (rantai per tenant, kolom tahun BB:BU / CC:CV / DC:DV / EC:EV / FC:FV; ringkasan FZ:GC). Dibandingkan per mata rantai di `engine/tests/test_case_k21.py` terhadap `engine/tests/golden/k21_excel.json` (dibuat `tools/extract_k21.py`). Semua temuan diputuskan mengikuti aturan v2 yang sudah ada (kolom terakhir); tidak ada rumus baru.

| # | Lokasi | Temuan | Dampak | v2 |
|---|---|---|---|---|
| A35 | `Model!GE9:GW9` | Total CHC tahun ke-t = `SUM(FD20:FW29)` dengan rentang relatif yang bergeser → tahun 2 menjumlah CHC tahun 2–20 seluruh flow, dst. | CHC th 2 Rp 17,8 T (seharusnya Rp 0,026 T); NPV shipping Excel Rp 428,8 T didominasi galat ini | CHC (B/M pelabuhan luar) = q × tarif per call, satu tahun (§5.4) |
| A36 | `Model!FZ3`, `GD12:GW12`, `GB21`, `GB30` | PV memakai 2 % padahal WACC yang dinyatakan 10 % (`Model!AE19`) | NPV Excel terlalu besar dibanding asumsi kelompok | `params.discount_rate` = 10 % (keputusan pengguna 2026-11-29); 2 % bisa diuji sebagai skenario |
| A37 | `Data Kapal!K9` → `Model!AG4` | Payload SJW Trans (PK1) = 60 % DWT **dalam ton** (2.466) sedangkan PK2–PK5 berisi kapasitas TEU; demand petikemas dalam TEU dibagi angka itu | kapal petikemas terpilih dianggap 14× lebih besar: frekuensi in.fantasi th 4 = 43 call (v2 598), armada & biaya PK jauh terlalu kecil; PK1 terpilih di Excel karena galat ini | kapasitas TEU bawaan ⌊0,85·DWT/20⌋ = 174 TEU (§5.2); PK2–PK5 = kolom Payload |
| A38 | `Model!BB59:BU68`, `BB217:BU226` | armada = `⌈RTD_hari / lama konsumsi⌉` dengan RTD dibulatkan ke hari penuh lebih dulu | armada bisa +1 (in.jasa th 2: 17 vs 16) | `N = ⌈F_req / ⌊CD/RTD⌋⌉`, RTD kontinu (§5.3, A1) |
| A39 | `Model!BB98:BU120`, `BB144:BU166` (`$AA$33`) | AT+WT+IT 4 jam ditambahkan di pelabuhan asal/tujuan **dan** di KEK | RTD +4 jam per voyage | `it_hours` = 4 di tambatan KEK, AT = WT = 0, sekali per call (§5.3; asumsi kasus `it_hours`) |
| A40 | `Model!BB98:BU120`, `BB191:BU200`, `DC9:DV30`, `DZ7:EV55`, `EZ7:FV16`, `CC55:CV64` | waktu di pelabuhan asal, sea time, BBM, biaya pelabuhan, TCH, berth-days berupa **nilai statis** (tidak ikut berubah saat kapal diganti), sebagian dari pilihan kapal lama (sea time out.jasa 147,1 jam = Vs 15 kn; kapal CC5 14,5 kn → 152,2 jam); waktu di pelabuhan asal dari payload, bukan muatan per call; flow PK dihitung muat **dan** bongkar di kedua ujung | rantai tidak konsisten dengan kapal terpilih (seperti A11 K15); waktu sandar PK dua kali | semua dihitung dari kapal rencana; bongkar di satu ujung, muat di ujung lain (§5.3) |
| A41 | `Model!CC55:CV64`, `CC74`, `CC91:CC92`, `CC100:CC103` | berth-days = ship-days × LOA kapal / LOA maks (statis); jetty CC memakai unit tambatan 200 m; panjang dermaga × 1,2; tahapan = Σ penambahan 5 tahun | jetty ke-3 th 10 (v2 th 7, lookahead 7 th) | dermaga menerus `⌈shipDays·LOA/L_unit⌉`, jetty `⌈shipDays⌉` (§5.5, A16); staging fase (§5.8) |
| A42 | `Model!GA57:GA58`, `C25:C26`, `C39:C40` | label alat MP/CC tertukar (MLA-2 tertulis untuk MP, HMC-3 untuk CC); bentuk muatan outbound PT C / PT D tertulis CK (datanya GC / PK) | hanya label | alat mengikuti jenis terminal: MP = HMC-3, CC = MLA-2 |
| A43 | `Tarif Pelabuhan Baru!B17:N26`, `Model!DZ7:EV55`, `FC20:FV29` | jasa labuh/tambat/pandu/tunda & B/M dikenakan juga di pelabuhan KEK (kelas I atau Utama, berbeda per flow) | biaya pelabuhan & CHC KEK masuk shipping cost | TERSUS milik sendiri tanpa jasa kepelabuhanan (`port_charges = none`, keputusan K15); tarif pelabuhan luar per kelas (§5.4) |
| A44 | `Model!IH33:IH34` | panjang trestle = regresi linier 33,826·D + 215,13 dari profil batimetri | CC 681,9 m / MP 702,2 m (v2 695 / 708 m) | x* = interpolasi profil `kek_site.bathymetry` (§5.7) |
| A45 | `Pelabuhan Inbound New!D8:G8`, `Pelabuhan Outbound New!D8:G8` | LOA Max = panjang dermaga (Malili, Bungkutoko, Lok Tuan), 0,85 × dermaga (Ambon), atau 40 m (Tokyo, Pasir Panjang — sama dengan kolom produktivitas); kapal CK5 (T 12 m) dipilih untuk Bungkutoko (kedalaman 10 m) | kelayakan tidak dicek; rencana kelompok memuat kapal yang tidak bisa masuk | `max_loa_m` hanya batas eksplisit; dermaga ≥ 0,85·LOA & draft ≤ kedalaman (§5.2); kapal gugur dilaporkan, optimizer hanya memilih kapal layak |
| A46 | `Muatan new!J62`, `Proyeksi!I37:V37` | 1 TEU makanan ringan = ⌊31,93 m³ / 1 m³⌋ = 31 kardus (volume, tanpa cek susunan) = 15,5 t; out.baru = 0,5 · gandum / 15,5 | TEU out.baru th 7 177.419 (v2 275.000: 20 kardus 1 × 1 × 1 m muat di 5,758 × 2,325 × 2,385 m = 10 t/TEU) | flow dalam ton, konversi TEU oleh engine dari kemasan (§5.1) |
| A47 | `Model!EZ7:FV16` | TCH per flow per tahun = nilai statis, tidak dikali jumlah kapal (in.jasa Rp 9,7 M/th untuk 16–24 tanker) | biaya charter hampir hilang dari shipping cost (v2 in.jasa th 1 Rp 1,95 T) | `tarif(a·DWT + b) · kurs · CD · N_ship` (§5.4); titik tarif dari sheet `TCH` K21 |
| A48 | `Model!CC120:CC121`, `GB27:GB28` | jumlah alat per tambatan dari `$AA$34` (unit tambatan 200 m) bukan LOA kapal → selalu 2 (CC) / 3 (MP); biaya alat MP memakai harga MLA (`HC5:HC7`) | alat MP 18 th 20 (v2 12: LOA terpanjang 189,99 m → 2 per tambatan) | `nEq` dari LOA kapal terpanjang di terminal (§5.5); harga alat terminal itu |

### 11.3 Temuan audit Excel K24 (Tahap 12c)
Workbook `Perencanaan Transportasi Laut Kelompok 24 (2).xlsx`, rantai final sheet `Model Hitung Baru` (kolom tahun G:Z; dirujuk `Kesimpulan`), data `Data Pendukung`, `Data Pelabuhan`, `Biaya Pelabuhan`; sheet versi lama (`Model`, `Model Hitung`, `Model Awal`, `… (2)`, `TIME`) tidak dipakai. Dibandingkan per mata rantai di `engine/tests/test_case_k24.py` terhadap `engine/tests/golden/k24_excel.json`. Sama dengan Excel: demand semua flow (TEU kabel lewat kemasan), sea time semua flow, frekuensi 6 flow, RTD + waktu sandar KEK + BBM (× N kapal) in.okinawa / in.gerai / out.indo persis, tarif TCH tanker & GC, tambatan & alat CC tiap tahun, kedalaman MP 12 m.

| # | Lokasi | Temuan | Dampak | v2 |
|---|---|---|---|---|
| A49 | `Data Pendukung!AY51` | koefisien a regresi TCH curah kering = 0,953, padahal regresi titik AU54:AW57 = 0,0953 (salah ketik × 10) | TCH DB 5 45.934 USD/hari (v2 16.436) | regresi dari titik (§5.4); titik = (batas bawah rentang DWT, tarif) — untuk tanker & GC sama dengan koefisien Excel |
| A50 | `Model Hitung Baru!DQ20:DQ29` | payload = V·ρ selama V·ρ ≤ DWT **penuh**; 90 % DWT baru dipakai bila V·ρ > DWT | payload PT 5 HSD 112.679 t = 97,5 % DWT; frekuensi th 20 in.indo 78 (v2 84), in.hasta 98 (101), out.okinawa 142 (147) | payload = min(0,9·DWT, V·ρ) (§5.2, `cargo_capacity_m3`) |
| A51 | `DQ10`, `DQ15:DQ16` | TEU per call = ROUNDUP(0,9·DWT / berat per TEU), tanpa tara kontainer | kabel PK 4: 4.869 TEU/call (v2 4.373, tara 1,9 t); in/out.gajah 5.900 / 4.086 (v2 5.899 / 4.085, F sama) | mode `per_ship`: ⌊0,9·DWT / (t/TEU + tara)⌋; flow TEU 20 t nominal (§5.2) |
| A52 | `Model Hitung Baru!G112:Z116` (baris 112, 115, 116) | waktu sandar petikemas di KEK = (q/prod + IT) × 2 | waktu sandar & berth-days PK dua kali → tambatan MP th 20: 8 (v2 5) | bongkar di satu ujung, muat di ujung lain, sekali per call (§5.3; sama dengan A40 K21) |
| A53 | `DF7:DF16`, `CU26:CU33` | panjang kapal = LOA × 1,35 (CC) / × 1,15 (MP), dipakai untuk berth-days **dan** rentang jumlah alat per kapal | GC 4 (200 → 230 m) & GC 5 (210 → 241,5 m) dilayani 3 HMC (v2 2) → waktu sandar lebih pendek, berth-days lebih panjang | berth-days `⌈shipDays·LOA/L_unit⌉` (§5.5); alat per kapal dari LOA (A10) |
| A54 | `B254`, `G257:Z266` | armada = ROUNDUP(RTD·F / 365) (voyage pecahan) | in.gajah th 16 dengan RTD & F Excel: 4 kapal (aturan v2: 5) | `N = ⌈F / ⌊CD/RTD⌋⌉` (A1) |
| A55 | `Data Pendukung!AU33:AY43`, `AO22:AO26` | regresi TCH petikemas dibuat dari rentang **TEU** (0–8.500 TEU) tetapi diterapkan pada **DWT** | PK 4 1,19 jt USD/hari (v2 117.990 dari 8.102 TEU), PK 5 1,71 jt; TCH petikemas Rp 73,8 T dari Rp 78,6 T TCH th 20 — mendominasi biaya pelayaran Excel | ukuran regresi = kapasitas TEU untuk tipe `size_basis = teu` (§5.4) |
| A56 | `G317:Z341` | biaya BBM = liter (sudah × F) × harga × **N kapal** | BBM berlipat jumlah kapal (in.gerai × 7) | liter × harga (A9) |
| A57 | `A495:A498`, sheet `Perencanaan Fasilitas Daratan` | investasi fasilitas darat (tangki, lapangan, gudang) dihitung di sheet tersendiri tetapi tidak masuk total biaya & unit cost | objektif Excel tanpa penyimpanan | penyimpanan masuk investasi (§5.6; parameter acuan K15) |
| A58 | `Biaya Pelabuhan`, `G347:Z416` | tarif per pelabuhan dalam 10 bentuk (labuh tetap + variabel, labuh Tokyo per 12 jam per rentang GT, tunda per rentang LOA Jurong / per jam × 2 kapal tunda / tetap Benoa, B/M petikemas isi **+ kosong** per TEU) | komponen tak terpetakan kecil (labuh tetap Jurong Rp 0,39 jt & Shanghai Rp 0,35 jt per call, labuh Tokyo); tarif kosong E64/E168/E205 dikenakan ke tiap TEU isi | satu kelas tarif per pelabuhan (keputusan pengguna 2026-11-29; sheet `Tarif`/`Tarif tunda`); tunda per gerakan = tarif per call ÷ 2; Jurong = rentang LOA 145–250 m (semua kandidat tanker); B/M isi saja |
| A59 | `G392:Z401` | jasa tambat di pelabuhan asal/tujuan memakai waktu sandar di **KEK** (`ROUNDUP(Z102)` dst.) | etmal tambat pelabuhan luar dari lama sandar KEK | `⌈tPortExt⌉` etmal di pelabuhan itu (§5.4, A15) |
| A60 | `G364:Z364` | tunda Bontang `(X32 + E33·GT) × 5 jam`: X32 kosong, seharusnya E32 (tarif pokok Rp 3,675 jt) | tarif pokok tunda hilang | `(E32 + E33·GT) × 5 jam` per call |
| A61 | `C476`, `Z477` | "kenaikan bbm" 1 %/th dikenakan ke seluruh biaya pelayaran (TCH, jasa pelabuhan, B/M) | biaya pelayaran th 20 × 1,208 | parameter `shipping_escalation` + pilihan komponen (keputusan pengguna 2026-11-29); K24 = ketiga komponen seperti Excel (§5.4) |
| A62 | `CO51:CO52`, `G423:Z423` | alat MP per tambatan dari unit tambatan 200 m → selalu 2 | alat MP = 2 × tambatan (th 20: 16; v2 15 = 5 × 3 dari LOA PK 5 332 m) | `nEq` dari LOA kapal terpanjang di terminal (A48 K21) |
| A63 | `DV17`, `DW17`, `EF36` | kedalaman perlu CC = draft tanpa clearance (MP + 1 m), lalu jarak trestle CC + 100 m "koreksi kedalaman CC" | CC 11,5 m (v2 12,5) | satu aturan untuk semua terminal: T + 1 m (`depth_rule = margin`, §5.7) |
| A64 | `EK25:EK26`, `DW17:DW18` | panjang trestle = regresi linier jarak = 4,0461·D + 75,33 dari profil `EE11:EF29` | MP 123,9 m (v2 165,8), CC 221,9 m (v2 167,1) | x* = interpolasi profil (§5.7; A44 K21) |
| A65 | `G478:Z503`, `E481:E493` | PV pelayaran per tahun (−PV ke th t−1) dijumlahkan dengan anuitas investasi; investasi dibawa ke th 1 dengan FV; unit cost per tahun dijumlah lalu di-PMT; petikemas × 22 t/TEU | objektif Excel anuitas UC Rp 1,50 jt/t; PV pelayaran Rp 814.357 T (didominasi A55) tidak dibandingkan | NPV biaya total ke th 0 = objektif (A31, A33); levelized UC dilaporkan |
| A66 | `DM7:DN16` | batasan draft pemilihan kapal = angka ketik tangan, berbeda dari draft pelabuhan `Data Pendukung!D2:I6` | rencana memuat DB 5 di Amamapare (T 8,6 > 7,2 m, LOA 180 > 150 m) dan GC 5 di Ambon (T 11 > 9 m, LOA 210 > 150 m) | kelayakan dari data pelabuhan (§5.2); kapal gugur dilaporkan, optimizer hanya memilih kapal layak |

**Hasil K24 (Tahap 12c):** rencana kelompok dihitung engine NPV Rp 182,10 T (dua kapal gugur, A66); MILP HiGHS optimum Rp 177,24 T (−2,7 %, terbukti, < 1 s; tanker PT 3 menggantikan PT 4/PT 5 di tiga flow, GC 1–2, DB 3, PK 1/PK 5).

### 11.4 Rangkuman generalisasi Tahap 12 (K15 → K21 → K24)
Asumsi engine yang ternyata khusus K15 dan diubah menjadi data/parameter (bawaan = perilaku K15, golden K15 tidak berubah):

| Asal | Generalisasi | Tempat |
|---|---|---|
| semua | input lewat template standar (bukan pemetaan sel per kelompok) | §4.11, Tahap 12a |
| K21 | titik tarif charter per tipe kapal dari kasus (sheet `TCH`) | §4.11 |
| K24 | payload dibatasi volume ruang muat × massa jenis (`cargo_capacity_m3`) | §5.2 |
| K24 | batas berat petikemas per kapal (`teu_weight_mode = per_ship`) | §5.2 |
| K24 | eskalasi biaya pelayaran dengan pilihan komponen (`shipping_escalation`, `escalate_*`) | §5.4 |
| K24 | kode kelas tarif bebas + buku tarif di template (`Tarif`, `Tarif tunda`) | §4.11, §5.4 |
| K24 | titik TCH boleh berukuran 0 (batas bawah rentang) | §4.6 |

Sudah umum sebelum Tahap 12 dan cukup diisi data: produktivitas pelabuhan total / per alat, kecepatan ballast per kapal, aturan kedalaman faktor / margin, staging per fase, objektif NPV (K21 NPV; K24 anuitas UC → NPV + levelized UC), satu komoditas berbeda per arah (HSD → HSD, komponen → alat elektronik, bijih → kabel). Perbaikan engine yang ditemukan K24: syarat B&B dengan eskalasi aktif (`bnb_valid` membaca field `refs`/`note` sebagai umur aset). Di luar cakupan tetap: hub-spoke (K7), rute segitiga (§12).

### 11.5 Audit keandalan engine & sisa K15 (Tahap 14a, 2026-12-05)
Uji di luar tiga kasus golden (`engine/tests/test_robustness.py`, 32 test): **invarian** pada K15/K21/K24 (harga BBM, kurs, eskalasi pelayaran naik → NPV naik; diskonto naik → NPV turun; biaya pelayaran = BBM ME + AE + TCH + pelabuhan; payload kapal naik → frekuensi flow ton tidak naik; urutan flow & kapal tidak mengubah NPV; membuang kandidat kapal tidak memperbaiki optimum MILP), **kasus tepi** (flow tanpa kapal, kapal terlalu lambat, tanpa kapal layak, demand mendekati nol, eskalasi + staging saat dibutuhkan), **uji acak** perturbasi sah (volume ×0,01–×20, kecepatan, produktivitas pelabuhan ×0,05–×10, harga BBM, diskonto 0–25 %, BOR, kapal rencana acak; eksplorasi 171 kombinasi + 12 seed tetap di test): tanpa galat Python, tanpa angka tak hingga/biaya negatif. Validasi `Case` menolak data tak sah dengan pesan jelas (volume maks < awal, tahun mulai di luar horizon, volume awal ≤ 0).

| # | Temuan | Perbaikan |
|---|---|---|
| R1 | NPV/total diam-diam parsial: flow tanpa kapal atau rantai gagal (mis. RTD > hari operasi) tidak ikut, NPV tetap tampil — bila semua gagal NPV = 0 | `CalcResult.incomplete` (flow → alasan); bar atas "hasil belum lengkap · n flow" (ke layar 6), lencana di KPI NPV layar 9 |
| R2 | pesan galat rantai tanpa konteks ("RTD melebihi hari operasi") | diawali id flow + nama kapal |
| R3 | optimasi "Infeasible" tanpa sebab | `/optimize` mencatat tiap flow tanpa kapal layak beserta alasan gugurnya |
| R4 | MILP galat `min()` bila flow tidak berlayar di seluruh horizon (F = 0) | flow tanpa pelayaran dilewati di blok terminal/perairan |
| R5 | B&B galat bila eskalasi aktif (`bnb_valid` membaca `refs`/`note` sebagai umur aset; ditemukan Tahap 12c) | iterasi `LifeKey` (sudah diperbaiki 12c, kini dites) |
| U1 | layar 7: flow yang dirinci bawaan `in.damai` (K15) → kosong di K21/K24 | flow pertama kasus aktif |
| U2 | klaim data "di K15" di layar 4 (kompatibilitas, TCH, tipe kapal) & tabel tarif | "kasus aktif" (+ sheet template) |
| U3 | laci jejak "Excel <sel>" untuk semua kasus padahal rujukan registry dari workbook K15 | "Excel K15 <sel>"; catatan placeholder contoh hanya untuk K15 |

**Batas yang disadari (belum diubah):** rujukan sel & daftar audit di registry hanya K15 (A1–A34; temuan K21/K24 A35–A66 ada di §11.2–11.3, sel asal kasus lain di `refs` input); flow dengan volume 0 tidak diizinkan (pakai `start_year`); MILP dengan staging saat dibutuhkan / eskalasi > diskonto = didekati (dilaporkan `exact = false`); catatan metodologi di layar 8, 9, 11 menyebut audit K15 sebagai asal koreksi.

---

## 12. Di luar cakupan (sekarang) & ekstensi nanti
- Varian hub-and-spoke / feeder multi-port (K7) dan rute segitiga asal→KEK→tujuan (disebut di laporan K15 tapi Excel memakai rute bolak-balik terpisah; struktur data sudah disiapkan).
- Armada campuran (>1 tipe kapal per flow).
- UI dua bahasa (v2 berbahasa Indonesia saja).
- Simulasi penjadwalan harian & inventori (K7 `Penjadwalan`).
- Layout AutoCAD (cukup ringkasan dimensi), analisis lingkungan/oseanografi.
- ~~Multi-user, login, server~~ → **masuk roadmap** (keputusan pengguna 2026-12-05): multi-user ±8–10 pengguna = Tahap 17, deploy VPS = Tahap 18 (§13 no. 21). Tetap di luar cakupan: skala besar, penyuntingan bersama satu kasus secara real-time.
- Perhitungan jarak otomatis dari peta.
- Kecocokan alat B/M per bentuk muatan di dermaga MP (mis. GC pakai HMC, CK pakai grab/conveyor) — sekarang semua muatan MP memakai HMC; dicatat dari review Milestone A (2026-11-22).
- **Agenda: Vesper sebagai modul AI (skill / server MCP)** — dicatat 2026-12-05 atas permintaan pengguna, **belum masuk roadmap**. Gagasan: server MCP tipis di atas engine (`tpt_engine`, bukan lewat UI) dengan tool `list_cases`, `get_case`, `validate_case`, `calculate` (hasil berkunci id registry), `compare_ships`, `optimize`, `explain_variable` (rumus, dependensi, sel Excel, temuan audit dari registry), `run_scenario`/`sensitivity`, `import_template` / `export_template`; resource = registry variabel, SPEC, daftar audit, kasus contoh. Skill pendamping memuat alur kerja TPT (urutan input → hitung → optimasi → laporan) dan aturan jujur (`placeholder`, audit A#). Prasyarat: kontrak API stabil & berversi, galat validasi yang bisa dibaca mesin (sudah ada: `TemplateIssue`, galat Pydantic per field), mode hitung tanpa state server (sudah ada).

---

## 13. Keputusan (dulu pertanyaan terbuka) — 2026-11-21
| # | Topik | Keputusan |
|---|---|---|
| 1 | Kasus utama | **K15 KI Batam** (data contoh UI + golden test); K21 & K24 di Tahap 12 |
| 2 | Objektif | **NPV total cost** (default); unit cost (Rp/ton & Rp/TEU terpisah) tetap metrik — objektif unit cost ditunda (Tahap 9a, 2026-11-28: demand tidak bergantung keputusan, min levelized dengan TC penuh ≡ min NPV) |
| 3 | Bug Excel | **langsung versi terkoreksi**, tanpa flag kompatibel Excel (§11) |
| 4 | Armada | **homogen dulu**; campuran = ekstensi |
| 5 | Rute | **bolak-balik dulu** (A-K-A, K-F-K); data rute siap untuk segitiga |
| 6 | Stack | **React (Vite) + engine Python (FastAPI), tanpa DB** (§9) |
| 7 | LCT | **ya** — daftar tipe kapal & matriks kompatibilitas bisa diedit per kasus |
| 8 | Bahasa UI | **Indonesia**, istilah teknis tetap (RTD, BOR, TCH, DWT, LOA) |
| 9 | Alokasi biaya bersama ke flow (2026-11-24, keputusan pengguna) | **berbasis pemakaian**: biaya pelayaran langsung per flow; dermaga/jetty, alat B/M, dan trestle/keruk per terminal dibagi menurut berth-days flow; penyimpanan & alat lapangan per fasilitas menurut arus Q; alur & kolam putar (bila nanti diberi biaya) menurut jumlah call. Diterapkan di Tahap 8c (2026-11-27, §5.9): kapasitas menganggur dipisah (flow menanggung porsi terpakai), alur & kolam putar belum berbiaya |

| 10 | Ruang keputusan optimizer (2026-11-28, Tahap 9a) | kapal per flow (feasible) + alat per terminal + mode perairan; kecepatan = Vs, staging dari plan; satu kapal 20 th (opsi ganti per fase di Tahap 9b); kombinasi gagal dibuang + alasan; level kedalaman = T_k distinct kandidat dengan aturan kedalaman |
| 14 | Skenario & sensitivitas (2026-11-28, Tahap 10) | skenario di file kasus (`Case.scenarios`); rencana diwarisi bawaan + opsi optimasi ulang / rencana tersimpan; tornado rencana dikunci, rentang bisa diedit; pemilih bar atas memuat skenario ke kasus aktif; baseline = kolom pertama, bisa dipilih |
| 15 | Laporan & export (2026-11-29, Tahap 11) | xlsx di engine (openpyxl runtime); PDF = cetak browser; rangkuman = blok ala sheet `Rangkuman` dengan isi engine, kolom fase = nilai akhir fase (arus biaya & investasi = Σ fase); export = kasus aktif + lembar skenario/tornado bila sudah dihitung; import workbook Excel ditunda ke Tahap 12; jejak CSV semua variabel format panjang (§9.5) |
| 16 | Input Excel & Tahap 12 (2026-11-29, Tahap 12a) | **template Excel standar sederhana** (usulan pengguna) menggantikan pemetaan sel per workbook; isi = inti di sheet tabel + Kasus kunci–nilai, sisanya dari acuan K15 kecuali diubah di Parameter lanjutan; round trip setara secara hasil; K21/K24 masuk template lewat skrip sekali pakai (sel sumber dicatat); validasi K21/K24 = angka kunci + audit (bukan tiruan rumus penuh); fitur baru engine hanya bila dipakai hasil akhir kelompok; UI: layar 0 (unduh, import) + layar 11 (export template); Tahap 12 dipecah 12a template · 12b K21 · 12c K24 (§4.11) |
| 17 | Validasi K21 (2026-11-29, Tahap 12b) | jalur skrip → template standar → `read_template` → refs sel sumber → `cases/k21-gresik.json`; data yang tidak ada di K21 dari acuan K15, data K21 dipakai bila ada (harga dermaga Rp/m², jetty, trestle, keruk, tarif B/M TEU kelas III, aturan alat per LOA, mode produktivitas pelabuhan per alat); diskonto = WACC 10 % (`Model!AE19`, bukan 2 % PV Excel, A36); validasi per mata rantai + audit A35–A48 (total NPV Excel tidak dibandingkan, rusak A35); template ditambah sheet opsional `TCH` (titik tarif charter per tipe kapal — satu-satunya generalisasi yang dipakai hasil akhir K21) (§4.11, §11.2) |
| 18 | Validasi K24 & generalisasi (2026-11-29, Tahap 12c) | jalur sama dengan K21 (skrip → template → `read_template` → refs → `cases/k24-palu.json`), data K24 bila ada, sisanya acuan K15; diskonto 6,5 % (`Model Hitung Baru!C475`). Keputusan pengguna: payload = min(0,9·DWT, V·ρ) dengan field kapal `cargo_capacity_m3`; Vs = VS Average, V ballast = VS Max; satu kelas tarif per pelabuhan (kode kelas bebas, sheet `Tarif`/`Tarif tunda`); eskalasi biaya pelayaran = parameter dengan pilihan komponen (K24: BBM, TCH, pelabuhan 1 %/th). Ditambah agen (sejalan arahan "jadikan parameter"): `teu_weight_mode` (`per_teu` K15 / `per_ship` K24). Audit A49–A66, rangkuman generalisasi §11.4 (§4.11, §5.2, §5.4, §11.3) |
| 19 | Paket jalan-lokal (2026-11-29 / 12-05, Tahap 13a) | Tahap 13 dipecah: 13a jalan-lokal dulu, 13b polishing UI (keputusan pengguna). Satu perintah `tools/run.ps1` / `v2/Vesper.cmd`, FastAPI menyajikan build web di satu port (127.0.0.1:8000), build ulang otomatis bila sumber web / kasus berubah, panduan instalasi Windows di `v2/README.md` (prasyarat uv + Node LTS); tanpa installer / build siap pakai di git (`dist/` tetap di-gitignore) (§9.1) |
| 20 | Polishing UI (2026-12-05, Tahap 13b) | Dark mode ikut sistem + sakelar Terang/Gelap/Sistem di Pengaturan (localStorage); responsif desktop ≥ 1280 / tablet 768–1279 penuh fungsi (sidebar ringkas, laci melayang) / ponsel < 768 baca & navigasi (menu); WCAG 2.1 AA dengan varian teks lebih gelap untuk biru & hijau (bidang tetap palet asli); font Chivo dibundel (Fontsource). Dikerjakan dalam satu sesi (tidak dipecah) (§8) |
| 21 | Rencana lanjutan (2026-12-05) | Roadmap ditambah Tahap 14 audit & robustness (14a uji engine & sisa K15, 14b template 4 sheet inti + import yang menanyakan data kurang, 14c inti voyage + `/api/voyage` sebagai fondasi aplikasi turunan), 15 kasus contoh & soal per kelompok, 16 mode wizard, 17 multi-user (±8–10 pengguna bersamaan: akun & pendaftaran — kode akses email atau undangan, diputuskan nanti —, ruang kerja per pengguna dengan kasus contoh baca-saja + duplikat, antrean optimasi, hasil disimpan per versi kasus), 18 persiapan deploy VPS (1 vCPU, RAM ±1 GB). Modul AI (skill/MCP) = agenda di §12, belum di roadmap |
| 22 | Audit keandalan (2026-12-05, Tahap 14a) | Hasil parsial tidak boleh tampil sebagai total: `CalcResult.incomplete` + penanda UI; uji invarian, kasus tepi, dan uji acak jadi bagian test tetap (`test_robustness.py`); temuan R1–R5, U1–U3 (§11.5) |
| 23 | Template versi 2 & import bertanya (2026-12-05, Tahap 14b) | 4 sheet inti (Tenant & muatan dengan tenant & komoditas digabung, Pelabuhan, Kapal, Alat BM) + Parameter; sheet lain opsional; data kurang ditanyakan (wajib + disarankan dengan usulan) lewat dialog & `/api/template/resolve`; versi 1 diganti total, skrip ekstraksi K21/K24 ikut diubah (§4.11) |
| 24 | Inti voyage & `/api/voyage` (2026-12-06, Tahap 14c) | rantai §5.1–5.4 satu kapal × satu rute × satu muatan tanpa `Case` (`calc/core.py`); rantai Vesper memanggil lapisan yang sama (satu sumber rumus, hasil tiga kasus identik); `POST /api/voyage` dengan `base_case` opsional untuk melengkapi params, tarif, tipe kapal (§5.10) |
| 25 | Soal latihan (2026-12-06, Tahap 15a) | berkas pendamping `cases/<id>.soal.json`; Bagian A (rantai manual rencana kelompok) + B (optimasi & skenario); kunci dihitung engine dari kasus asli saat diminta, tidak disimpan; tampil di layar baru 12 · Latihan soal (Peta variabel → 13); tanpa nama/NRP mahasiswa (§4.12) |
| 26 | Mode wizard (2026-12-06, Tahap 16a) | inti pembentuk kasus `read_book` di buku sel memori (xlsx & wizard = adapter, Case identik); wizard = pop-up dari *Kasus baru* / tombol *Wizard*; pustaka kapal & alat gabungan kasus contoh; dipecah 16a/16b (§4.13). Tahap 15b (soal K21/K24) ditunda |
| 27 | Solve & rangkuman wizard (2026-12-06, Tahap 16b) | Solve = calculate rencana isian + optimasi MILP (opsi bawaan, batas waktu 30/60/120 s) + hitung ulang; rencana optimum jadi `plans[0]`, rencana isian `plans[1]`; rangkuman KPI dari engine + export JSON/template + buka di mode lengkap; aksesibilitas pop-up (fokus langkah, kembali ke pembuka, axe 0 pelanggaran) (§4.13). **Tahap 16 selesai** |
| 28 | Multi-user (2026-12-07, Tahap 17a) | kode akses email tanpa sandi, pendaftaran terbuka dengan batas akun, SQLite + sqlite3 bawaan, simpan manual (versi) + draft otomatis, `VESPER_MODE=local|multi` (lokal tidak berubah); Tahap 17 dipecah 17a/17b/17c (§9.6) |
| 29 | Antrean hitung berat (2026-12-07, Tahap 17b) | proses anak per job (batal = proses dihentikan), 1 job aktif per pengguna & maks 20, MILP ≤ 120 s, hasil berkunci hash isi + label versi (dimuat saat membuka versi), mode lokal sinkron & mode multi wajib lewat `/api/jobs`; memori puncak optimasi K15 166 MB (§9.6) |
| 30 | Berbagi & keamanan dasar (2026-12-07, Tahap 17c) | berbagi baca-saja ke email pengguna terdaftar (izin duplikat, cabut), tanpa penanda kehadiran; batas 240/menit umum & 20/menit masuk per IP, upload 5 MB / JSON 10 MB, header keamanan + CSP, galat 500 generik; log aktivitas 90 hari + panel admin; ekspor data & hapus akun sendiri; kebutuhan Tahap 18 dirangkum (§9.6). **Tahap 17 selesai** |
| 31 | Paket deploy (2026-12-07, Tahap 18a) | arsip rilis (`tools/release.ps1`, membawa README) + scp; uv memasang Python 3.13; Cloudflare Tunnel (dashboard) langsung ke uvicorn `127.0.0.1:6969`, IP dari `CF-Connecting-IP`, tanpa Nginx/certbot; systemd (1 worker, batas memori, pengamanan dasar); skrip install/update (rollback otomatis)/rollback/backup/restore/smoke di `deploy/`; cadangan harian 14 generasi + unduh manual; uji Linux di VPS (18b, dari PC lain lewat remote control) (§9.6) |
| 32 | Uji VPS & batas laju per sesi (2026-12-07, Tahap 18b) | deploy uji lewat Cloudflare Tunnel lulus (skrip tanpa perubahan, SMTP sungguhan, keamanan dari luar, uji beban ringan; memori Linux K15 ±190 MB/job, cgroup puncak ±300 MB); batas laju per sesi 240/menit + plafon 1200/menit per IP (kelas di balik satu NAT), kode masuk tetap 20/menit per IP; `update.sh --force` menolak rilis aktif; peran admin dari env hanya saat masuk (didokumentasikan); latihan operasional diserahkan ke pemilik (§9.6). **Tahap 18 selesai** |
| 13 | Penjelasan optimizer (2026-11-28, Tahap 9c) | top-3 per flow = optimasi ulang terkunci (alat & mode solusi tetap, flow lain menyesuaikan); batasan aktif per flow + per terminal; Pakai solusi menimpa plans[0] + Kembalikan manual; optimum per mode hidup bawaan; unit cost nonaktif di UI |
| 12 | Optimizer MILP (2026-11-28, Tahap 9b) | HiGHS, bawaan 60 s & gap 0,1 %; tidak eksak (staging incremental, eskalasi > diskonto) → didekati + evaluasi ulang; kapal per fase bebas tanpa biaya ganti; seri → plan acuan; satu solusi + optimum per mode; metode milp (bawaan) / bnb |
| 11 | Aturan kedalaman (2026-11-28) | **bisa dipilih**: faktor · T (bawaan, K15 1,5 = Excel) atau T + margin (bawaan 1 m) — `kek_site.waterside.depth_rule`, `depth_margin_m` |
