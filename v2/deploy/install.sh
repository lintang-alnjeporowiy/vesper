#!/usr/bin/env bash
# Pemasangan pertama Vesper di Ubuntu 24.04 (Tahap 18a). Idempoten: aman dijalankan ulang.
# Publik lewat Cloudflare Tunnel (dikelola dari dashboard): hostname → http://localhost:6969. Tanpa Nginx/certbot (TLS
# di Cloudflare) dan tanpa port masuk 80/443.
#   sudo bash install.sh vesper-<versi>.tar.gz [--admin-user NAMA] [--with-ufw]
#     --admin-user  user SSH Anda dimasukkan ke grup vesper (boleh membaca cadangan untuk diunduh)
#     --with-ufw    firewall: tolak semua koneksi masuk kecuali OpenSSH (tunnel keluar dari VPS, tidak butuh port masuk;
#                   pastikan SSH Anda lewat port 22 atau lewat tunnel)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/common.sh"
need_root

TARBALL=${1:-}; shift || true
[ -n "$TARBALL" ] && [ -f "$TARBALL" ] || die "pemakaian: sudo bash install.sh vesper-<versi>.tar.gz [--admin-user U] [--with-ufw]"
ADMIN_USER=""; UFW=0
while [ $# -gt 0 ]; do
  case "$1" in
    --admin-user) ADMIN_USER=$2; shift 2 ;;
    --with-ufw) UFW=1; shift ;;
    *) die "opsi tidak dikenal: $1" ;;
  esac
done

say "paket sistem"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q curl ca-certificates openssl

say "user & direktori"
id vesper >/dev/null 2>&1 || useradd --system --home-dir "$VESPER_HOME" --shell /usr/sbin/nologin vesper
install -d -o vesper -g vesper -m 750 "$VESPER_HOME" "$RELEASES" "$VESPER_HOME/python" "$VESPER_HOME/.cache"
install -d -o vesper -g vesper -m 750 "$DATA"
install -d -o vesper -g vesper -m 750 "$BACKUP_DIR"
[ -n "$ADMIN_USER" ] && usermod -aG vesper "$ADMIN_USER"

say "uv (pengelola Python & paket)"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin INSTALLER_NO_MODIFY_PATH=1 sh
fi
uv --version

say "berkas deploy dari arsip"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
tar -xzf "$TARBALL" -C "$TMP" --strip-components=1
[ -f "$TMP/VERSION" ] || die "arsip bukan rilis Vesper (VERSION tidak ada)"

if [ ! -f "$ENV_FILE" ]; then
  say "membuat $ENV_FILE dari contoh (VESPER_SECRET acak)"
  install -o root -g vesper -m 640 "$TMP/deploy/vesper.env.example" "$ENV_FILE"
  sed -i "s/^VESPER_SECRET=$/VESPER_SECRET=$(openssl rand -hex 32)/" "$ENV_FILE"
else
  chown root:vesper "$ENV_FILE"; chmod 640 "$ENV_FILE"
  grep -q '^VESPER_PORT=' "$ENV_FILE" || echo 'VESPER_PORT=6969' >> "$ENV_FILE"
  echo "$ENV_FILE sudah ada — tidak diubah (selain VESPER_PORT bila belum ada)"
fi
VESPER_PORT=$(grep -E '^VESPER_PORT=' "$ENV_FILE" | tail -1 | cut -d= -f2)
if ss -ltn "sport = :$VESPER_PORT" | grep -q LISTEN && ! systemctl is-active --quiet vesper; then
  die "port $VESPER_PORT sudah dipakai proses lain — ganti VESPER_PORT di $ENV_FILE (dan hostname tunnel)"
fi

say "systemd"
install -m 644 "$TMP/deploy/vesper.service" "$TMP/deploy/vesper-backup.service" "$TMP/deploy/vesper-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable vesper.service vesper-backup.timer

if [ "$UFW" -eq 1 ]; then
  say "firewall (ufw): tolak masuk kecuali OpenSSH"
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow OpenSSH
  ufw --force enable
  ufw status
fi

say "rilis pertama"
bash "$TMP/deploy/update.sh" "$TARBALL"
systemctl start vesper-backup.timer

cat <<MSG

Selesai. Langkah berikutnya:
  1. sudo nano $ENV_FILE   → isi VESPER_ADMIN_EMAILS dan VESPER_SMTP_* (jangan ditempel ke chat)
  2. sudo systemctl restart vesper && sudo journalctl -u vesper -n 30
  3. Cloudflare Zero Trust → Networks → Tunnels → (tunnel VPS ini) → Public Hostname → Add:
     hostname Vesper Anda, Service HTTP, URL localhost:$VESPER_PORT
  4. Buka https://<hostname> → masuk dengan email admin; uji asap: sudo bash $CURRENT/deploy/smoke.sh
MSG
