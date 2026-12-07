#!/usr/bin/env bash
# Jalur & fungsi bersama skrip deploy Vesper (Tahap 18a). Di-source oleh skrip lain.
set -euo pipefail
VESPER_HOME=/opt/vesper
RELEASES=$VESPER_HOME/releases
CURRENT=$VESPER_HOME/current
DATA=/var/lib/vesper
BACKUP_DIR=$DATA/backup
ENV_FILE=/etc/vesper.env
KEEP_RELEASES=3
# port lokal uvicorn dari /etc/vesper.env (bawaan 6969)
VESPER_PORT=$(grep -E '^VESPER_PORT=' "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2 || true)
VESPER_PORT=${VESPER_PORT:-6969}
export UV_PYTHON_INSTALL_DIR=$VESPER_HOME/python
export UV_CACHE_DIR=$VESPER_HOME/.cache/uv

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
die() { printf 'GAGAL: %s\n' "$*" >&2; exit 1; }
need_root() { [ "$(id -u)" -eq 0 ] || die "jalankan dengan sudo"; }

# cek kesehatan: /api/health menjawab (mode multi) dalam batas waktu
health() {
  local tries=${1:-30}
  for _ in $(seq "$tries"); do
    if out=$(curl -fsS --max-time 3 "http://127.0.0.1:$VESPER_PORT/api/health" 2>/dev/null); then
      echo "$out" | grep -q '"mode":"multi"' && { echo "sehat: $out"; return 0; }
      echo "peringatan: layanan jalan tetapi bukan mode multi ($out) — periksa VESPER_MODE di $ENV_FILE"
      return 0
    fi
    sleep 1
  done
  return 1
}
