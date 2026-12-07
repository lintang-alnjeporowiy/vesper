"""Keamanan dasar (Tahap 17c, SPEC §9.6): batas ukuran isi permintaan, batas laju per sesi & plafon per IP (mode
multi), header keamanan, galat 500 generik. Tanpa layanan tambahan: penghitung di memori proses (satu proses uvicorn,
Tahap 18).
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import threading
import time
from collections import defaultdict

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import settings

log = logging.getLogger("vesper.security")
#: IP klien permintaan berjalan (dipakai log aktivitas)
CLIENT_IP: contextvars.ContextVar[str] = contextvars.ContextVar("vesper_client_ip", default="")

UPLOAD_PATHS = ("/api/template/import", "/api/template/resolve", "/api/cases/validate")
UPLOAD_MAX = 5 * 2**20  # import JSON/xlsx
BODY_MAX = 10 * 2**20  # isi JSON lain (kasus utuh ±0,1–1 MB)
DRAIN_MAX = 64 * 2**20  # isi kebesaran sampai batas ini dibuang dulu sebelum menjawab 413
RATE_GENERAL = 240  # permintaan /api per menit per sesi masuk (belum masuk: per IP) — mode multi
RATE_IP = 1200  # plafon /api per menit per IP: satu kelas di balik satu NAT/Wi-Fi berbagi IP (temuan Tahap 18b)
RATE_AUTH = 20  # permintaan /api/auth/request-code & verify per menit per IP
SESSION_COOKIE = "vesper_session"  # = auth.COOKIE (tidak diimpor: auth → audit → security)
AUTH_PATHS = ("/api/auth/request-code", "/api/auth/verify")
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


class _Window:
    """Penghitung jendela tetap per menit (kunci → [awal menit, jumlah])."""

    def __init__(self) -> None:
        self.data: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int) -> int:
        """Catat satu permintaan; kembalikan detik tunggu bila melewati batas, 0 bila boleh."""
        now = time.monotonic()
        with self.lock:
            w = self.data[key]
            if now - w[0] >= 60:
                w[0], w[1] = now, 0
            w[1] += 1
            if len(self.data) > 50_000:  # jaga memori: buang jendela usang
                for k in [k for k, v in self.data.items() if now - v[0] >= 60]:
                    del self.data[k]
            return int(60 - (now - w[0])) + 1 if w[1] > limit else 0

    def clear(self) -> None:
        with self.lock:
            self.data.clear()


WINDOW = _Window()


LOCAL_PEERS = ("127.0.0.1", "::1")


def client_ip(scope: Scope) -> str:
    """IP klien (batas laju & log aktivitas).

    - `VESPER_CLIENT_IP_HEADER` (mis. `cf-connecting-ip` untuk Cloudflare Tunnel, Tahap 18a): header itu dipakai hanya
      bila koneksi datang dari mesin sendiri (cloudflared di 127.0.0.1); uvicorn dijalankan `--no-proxy-headers`.
    - `VESPER_TRUST_PROXY=1` (proxy lain): entri **terakhir** X-Forwarded-For (yang ditambahkan proxy tepercaya), bukan
      entri pertama yang bisa dipalsukan klien.
    - selain itu: alamat koneksi."""
    c = scope.get("client")
    peer = c[0] if c else ""
    s = settings()
    want = s.client_ip_header.encode("latin-1") if s.client_ip_header else None
    if want and peer in LOCAL_PEERS:
        for k, v in scope.get("headers") or []:
            if k == want and v.strip():
                return v.decode("latin-1").strip()
    if s.trust_proxy:
        for k, v in scope.get("headers") or []:
            if k == b"x-forwarded-for":
                return v.decode("latin-1").split(",")[-1].strip()
    return peer


def session_key(scope: Scope) -> str | None:
    """Kunci batas laju untuk permintaan bercookie sesi: hash token (token tidak disimpan di penghitung). Cookie palsu
    yang terus diganti tetap tertahan plafon per IP."""
    for k, v in scope.get("headers") or []:
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                name, _, value = part.strip().partition("=")
                if name == SESSION_COOKIE and value.strip('"'):
                    return hashlib.sha256(value.strip('"').encode()).hexdigest()[:24]
    return None


async def _plain(send: Send, status: int, text: str, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    body = ('{"detail": "' + text.replace('"', "'") + '"}').encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            *(extra or [])]})
    await send({"type": "http.response.body", "body": body})


async def _drain(receive: Receive, declared: int) -> None:
    """Buang isi permintaan yang kebesaran tanpa menyimpannya (maks DRAIN_MAX) agar klien menerima jawaban 413, bukan
    koneksi terputus saat masih mengirim."""
    if declared > DRAIN_MAX:
        return
    while True:
        m = await receive()
        if m["type"] != "http.request" or not m.get("more_body"):
            return


class SecurityMiddleware:
    """ASGI: batas ukuran isi (413), batas laju (429, mode multi), header keamanan, galat tak tertangani → 500 generik."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        ip = client_ip(scope)
        CLIENT_IP.set(ip)
        s = settings()
        if s.multi and path.startswith("/api/"):
            sk = session_key(scope)
            wait = WINDOW.hit(f"i:{ip}", RATE_IP)
            if not wait:
                wait = WINDOW.hit(f"s:{sk}" if sk else f"g:{ip}", RATE_GENERAL)
            if not wait and path.startswith(AUTH_PATHS):
                wait = WINDOW.hit(f"a:{ip}", RATE_AUTH)
            if wait:
                await _plain(send, 429, f"terlalu banyak permintaan; coba lagi dalam {wait} s",
                             [(b"retry-after", str(wait).encode())])
                return
        limit = UPLOAD_MAX if path.startswith(UPLOAD_PATHS) else BODY_MAX
        for k, v in scope.get("headers") or []:
            if k == b"content-length" and v.isdigit() and int(v) > limit:
                await _drain(receive, int(v))
                await _plain(send, 413, f"isi permintaan terlalu besar (maks {limit // 2**20} MB)")
                return
        received = 0
        too_big = False

        async def guarded_receive() -> Message:
            nonlocal received, too_big
            m = await receive()
            if m["type"] == "http.request":
                received += len(m.get("body", b""))
                if received > limit:
                    too_big = True
                    raise ValueError("isi permintaan terlalu besar")
            return m

        started = False
        docs = path.startswith(("/docs", "/redoc"))

        async def send_headers(m: Message) -> None:
            nonlocal started
            if m["type"] == "http.response.start":
                started = True
                h = list(m.get("headers") or [])
                h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"),
                      (b"x-frame-options", b"DENY"), (b"permissions-policy", b"camera=(), microphone=(), geolocation=()")]
                if not docs:
                    h.append((b"content-security-policy", CSP.encode()))
                if s.cookie_secure:
                    h.append((b"strict-transport-security", b"max-age=31536000"))
                m = {**m, "headers": h}
            await send(m)

        try:
            await self.app(scope, guarded_receive, send_headers)
        except Exception:
            if too_big and not started:
                await _plain(send, 413, f"isi permintaan terlalu besar (maks {limit // 2**20} MB)")
                return
            log.exception("galat tak tertangani di %s", path)
            if not started:
                await _plain(send, 500, "galat internal server; coba lagi atau hubungi admin")
                return
            raise
