"""Lapisan multi-user Vesper (Tahap 17, SPEC §9.6): akun lewat kode email, sesi, ruang kerja & versi kasus.

Aktif hanya bila `VESPER_MODE=multi`; mode `local` (bawaan, run.ps1) tidak memakai login maupun database.
Engine (`tpt_engine`) tidak tahu apa-apa tentang lapisan ini — hitung tetap tanpa state (kasus utuh per permintaan).
"""
