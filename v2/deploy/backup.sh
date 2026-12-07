#!/usr/bin/env bash
# Cadangan database Vesper (Tahap 18a): API backup SQLite (aman saat layanan berjalan) → gzip; simpan 14 generasi.
# Dijalankan vesper-backup.timer (harian) dan update.sh (pra-update). Manual: sudo -u vesper bash backup.sh [label]
set -euo pipefail
PY=${VESPER_PY:-/opt/vesper/current/engine/.venv/bin/python}
DB=${VESPER_DB:-/var/lib/vesper/vesper.db}
OUT=${VESPER_BACKUP_DIR:-/var/lib/vesper/backup}
KEEP=${VESPER_BACKUP_KEEP:-14}
LABEL=${1:-harian}
[ -f "$DB" ] || { echo "database belum ada ($DB) — lewati"; exit 0; }
umask 027
TS=$(date -u +%Y%m%d-%H%M%S)
FILE="$OUT/vesper-$TS-$LABEL.db"
"$PY" - "$DB" "$FILE" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
dst.close(); src.close()
if ok != "ok":
    sys.exit(f"cadangan rusak: {ok}")
PY
gzip -9 "$FILE"
chmod 640 "$FILE.gz"
echo "cadangan: $FILE.gz ($(du -h "$FILE.gz" | cut -f1))"
# simpan KEEP cadangan harian terbaru (cadangan berlabel lain disimpan 30 hari)
# (belum ada cadangan harian → ls gagal; dengan pipefail itu menggagalkan skrip & update.sh berhenti diam-diam — temuan 18b)
{ ls -1t "$OUT"/vesper-*-harian.db.gz 2>/dev/null || true; } | tail -n +$((KEEP + 1)) | xargs -r rm --
find "$OUT" -name 'vesper-*.db.gz' ! -name '*-harian.db.gz' -mtime +30 -delete
