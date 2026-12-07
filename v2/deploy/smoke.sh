#!/usr/bin/env bash
# Uji asap di server Linux (Tahap 18a; dijalankan pertama kali di VPS pada 18b): test antrean (forkserver), multi-user,
# berbagi & keamanan, lalu ukur memori puncak per job dan proses API. Tidak menyentuh database produksi (DB sementara).
#   sudo bash /opt/vesper/current/deploy/smoke.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/common.sh"
need_root
cd "$CURRENT"
say "pytest (antrean forkserver, multi-user, berbagi, keamanan) — pytest & httpx dipasang sementara oleh uv"
sudo -u vesper -E env -u VESPER_MODE HOME="$VESPER_HOME" uv run --project engine --frozen --no-dev --with pytest --with httpx \
  pytest engine/tests/test_jobs.py engine/tests/test_multi.py engine/tests/test_share.py -q -p no:cacheprovider
say "memori puncak per job (proses anak forkserver) & proses API"
sudo -u vesper env -u VESPER_MODE engine/.venv/bin/python deploy/memcheck.py
