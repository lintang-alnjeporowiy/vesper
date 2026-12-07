#!/usr/bin/env bash
# Pasang rilis baru & ganti ke rilis itu (Tahap 18a). Gagal cek kesehatan → kembali otomatis ke rilis sebelumnya.
#   sudo bash /opt/vesper/current/deploy/update.sh vesper-<versi>.tar.gz [--force]
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/common.sh"
need_root
TARBALL=${1:-}; FORCE=${2:-}
[ -n "$TARBALL" ] && [ -f "$TARBALL" ] || die "pemakaian: sudo bash update.sh vesper-<versi>.tar.gz [--force]"

VER=$(tar -xzOf "$TARBALL" --wildcards '*/VERSION' | head -1 | awk '{print $1}')
[ -n "$VER" ] || die "VERSION tidak terbaca dari arsip"
DEST=$RELEASES/$VER
if [ -d "$DEST" ]; then
  [ "$FORCE" = "--force" ] || die "rilis $VER sudah terpasang (pakai --force untuk memasang ulang)"
  # rilis aktif tidak boleh dihapus selagi layanan (dan skrip ini sendiri) berjalan darinya — temuan 18b
  [ "$(readlink -e "$CURRENT" 2>/dev/null || true)" != "$(readlink -e "$DEST")" ] \
    || die "rilis $VER sedang aktif; --force hanya untuk rilis yang tidak aktif (rollback dulu atau buat versi baru)"
  rm -rf "$DEST"
fi

say "ekstrak $VER"
install -d -o vesper -g vesper -m 750 "$DEST"
tar -xzf "$TARBALL" -C "$DEST" --strip-components=1
chmod +x "$DEST"/deploy/*.sh
chown -R vesper:vesper "$DEST"
chmod -R go-w "$DEST"

say "paket Python (uv sync --frozen --no-dev)"
sudo -u vesper -E env HOME="$VESPER_HOME" uv sync --project "$DEST/engine" --frozen --no-dev --python 3.13 --quiet
sudo -u vesper "$DEST/engine/.venv/bin/python" -c "import tpt_api.app" || die "rilis $VER gagal diimpor"

PREV=$(readlink -e "$CURRENT" 2>/dev/null || true)
if [ -n "$PREV" ] && [ -f "$DATA/vesper.db" ]; then
  say "cadangan sebelum ganti rilis"
  sudo -u vesper env VESPER_PY="$DEST/engine/.venv/bin/python" bash "$DEST/deploy/backup.sh" pra-update \
    || die "cadangan pra-update gagal; rilis aktif tidak diganti"
fi

say "ganti ke $VER"
ln -sfn "$DEST" "$CURRENT.baru" && mv -T "$CURRENT.baru" "$CURRENT"
[ -n "$PREV" ] && [ "$PREV" != "$DEST" ] && echo "$PREV" > "$VESPER_HOME/previous"
systemctl restart vesper

if ! health 40; then
  echo "cek kesehatan gagal — log:"; journalctl -u vesper -n 40 --no-pager || true
  if [ -n "$PREV" ] && [ "$PREV" != "$DEST" ]; then
    say "kembali ke $(basename "$PREV")"
    ln -sfn "$PREV" "$CURRENT.baru" && mv -T "$CURRENT.baru" "$CURRENT"
    systemctl restart vesper
    health 40 || true
  fi
  die "rilis $VER tidak sehat"
fi

say "bersihkan rilis lama (simpan $KEEP_RELEASES terbaru)"
cur=$(readlink -f "$CURRENT"); prev=$(cat "$VESPER_HOME/previous" 2>/dev/null || true)
ls -1dt "$RELEASES"/*/ 2>/dev/null | sed 's:/$::' | tail -n +$((KEEP_RELEASES + 1)) | while read -r d; do
  [ "$d" = "$cur" ] || [ "$d" = "$prev" ] || { echo "hapus $(basename "$d")"; rm -rf "$d"; }
done
say "rilis aktif: $VER"
