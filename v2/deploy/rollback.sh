#!/usr/bin/env bash
# Kembali ke rilis sebelumnya (atau rilis tertentu) (Tahap 18a). Database tidak diubah — migrasi skema hanya maju;
# bila rilis baru sudah menaikkan versi skema, pulihkan cadangan pra-update dengan restore.sh.
#   sudo bash /opt/vesper/current/deploy/rollback.sh [versi]
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/common.sh"
need_root
if [ -n "${1:-}" ]; then TARGET=$RELEASES/$1; else TARGET=$(cat "$VESPER_HOME/previous" 2>/dev/null || true); fi
[ -n "$TARGET" ] && [ -d "$TARGET" ] || { echo "rilis tersedia:"; ls -1t "$RELEASES"; die "rilis tujuan tidak ditemukan"; }
CUR=$(readlink -f "$CURRENT")
[ "$CUR" != "$TARGET" ] || die "$(basename "$TARGET") sudah aktif"
say "ganti $(basename "$CUR") → $(basename "$TARGET")"
ln -sfn "$TARGET" "$CURRENT.baru" && mv -T "$CURRENT.baru" "$CURRENT"
echo "$CUR" > "$VESPER_HOME/previous"
systemctl restart vesper
health 40 || die "rilis $(basename "$TARGET") tidak sehat — periksa journalctl -u vesper"
