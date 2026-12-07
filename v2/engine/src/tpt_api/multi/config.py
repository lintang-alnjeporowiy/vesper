"""Konfigurasi multi-user dari env (dibaca ulang lewat `reset()` — dipakai test)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Settings:
    mode: Literal["local", "multi"] = "local"
    db_path: Path = Path.home() / ".vesper" / "vesper.db"
    secret: str = field(default_factory=lambda: secrets.token_hex(32))
    admin_emails: frozenset[str] = frozenset()
    max_users: int = 50
    cookie_secure: bool = False
    session_days: int = 14
    code_minutes: int = 10
    code_attempts: int = 5
    code_requests_per_window: int = 3
    code_window_minutes: int = 15
    mail_backend: Literal["smtp", "console", "memory"] = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: Literal["starttls", "ssl", "none"] = "starttls"
    secret_from_env: bool = False
    trust_proxy: bool = False
    client_ip_header: str = ""

    @property
    def multi(self) -> bool:
        return self.mode == "multi"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@lru_cache(maxsize=1)
def settings() -> Settings:
    mode = "multi" if _env("VESPER_MODE").lower() == "multi" else "local"
    host = _env("VESPER_SMTP_HOST")
    backend = _env("VESPER_MAIL_BACKEND").lower() or ("smtp" if host else "console")
    secret = _env("VESPER_SECRET")
    return Settings(
        mode=mode,  # type: ignore[arg-type]
        db_path=Path(_env("VESPER_DB") or Path.home() / ".vesper" / "vesper.db"),
        secret=secret or secrets.token_hex(32),
        secret_from_env=bool(secret),
        admin_emails=frozenset(e.strip().lower() for e in _env("VESPER_ADMIN_EMAILS").split(",") if e.strip()),
        max_users=int(_env("VESPER_MAX_USERS", "50") or 50),
        cookie_secure=_env("VESPER_COOKIE_SECURE").lower() in ("1", "true", "ya", "yes"),
        session_days=int(_env("VESPER_SESSION_DAYS", "14") or 14),
        mail_backend=backend if backend in ("smtp", "console", "memory") else "console",  # type: ignore[arg-type]
        smtp_host=host,
        smtp_port=int(_env("VESPER_SMTP_PORT", "587") or 587),
        smtp_user=_env("VESPER_SMTP_USER"),
        smtp_password=_env("VESPER_SMTP_PASSWORD"),
        smtp_from=_env("VESPER_SMTP_FROM") or _env("VESPER_SMTP_USER"),
        smtp_tls=(_env("VESPER_SMTP_TLS").lower() or "starttls"),  # type: ignore[arg-type]
        trust_proxy=_env("VESPER_TRUST_PROXY").lower() in ("1", "true", "ya", "yes"),
        client_ip_header=_env("VESPER_CLIENT_IP_HEADER").lower(),
    )


def reset() -> None:
    """Baca ulang env (test / setelah mengubah konfigurasi)."""
    from . import db, jobs

    jobs.stop()
    settings.cache_clear()
    db.reset()
    from .security import WINDOW

    WINDOW.clear()
