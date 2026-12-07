#!/usr/bin/env bash
# Pulihkan database dari cadangan (Tahap 18a): layanan dihentikan, database sekarang dicadangkan dulu ("pra-pulih").
#   sudo bash /opt/vesper/current/deploy/restore.sh /var/lib/vesper/backup/vesper-<waktu>-<label>.db.gz
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/common.sh"
need_root
SRC=${1:-}
[ -n "$SRC" ] && [ -f "$SRC" ] || { echo "cadangan tersedia:"; ls -1t "$BACKUP_DIR" | head -20; die "pemakaian: sudo bash restore.sh <berkas.db.gz>"; }
PY=$CURRENT/engine/.venv/bin/python
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
gunzip -c "$SRC" > "$TMP/vesper.db"
"$PY" -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); r=c.execute('PRAGMA integrity_check').fetchone()[0]; v=c.execute('PRAGMA user_version').fetchone()[0]; print('integritas', r, '· skema v', v); sys.exit(r!='ok')" "$TMP/vesper.db"
say "hentikan layanan & cadangkan database sekarang"
systemctl stop vesper
[ -f "$DATA/vesper.db" ] && sudo -u vesper bash "$CURRENT/deploy/backup.sh" pra-pulih
rm -f "$DATA/vesper.db-wal" "$DATA/vesper.db-shm"
install -o vesper -g vesper -m 600 "$TMP/vesper.db" "$DATA/vesper.db"
systemctl start vesper
health 40 || die "layanan tidak sehat setelah pemulihan — periksa journalctl -u vesper"
say "dipulihkan dari $(basename "$SRC")"
