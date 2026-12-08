"""Kirim kode masuk: SMTP (smtplib bawaan), `console` (dicatat ke log server — dev), `memory` (test)."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings

log = logging.getLogger("vesper.mail")
#: kotak keluar backend `memory` (test) dan `console` (dev): (email, subjek, isi)
OUTBOX: list[tuple[str, str, str]] = []


class MailError(RuntimeError):
    pass


def send(to: str, subject: str, body: str) -> None:
    s = settings()
    if s.mail_backend in ("memory", "console"):
        OUTBOX.append((to, subject, body))
        if s.mail_backend == "console":
            log.warning("[mail console] ke %s — %s\n%s", to, subject, body)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    try:
        if s.smtp_tls == "ssl":
            with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=20) as m:
                if s.smtp_user:
                    m.login(s.smtp_user, s.smtp_password)
                m.send_message(msg)
        else:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as m:
                if s.smtp_tls == "starttls":
                    m.starttls(context=ssl.create_default_context())
                if s.smtp_user:
                    m.login(s.smtp_user, s.smtp_password)
                m.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        log.error("gagal mengirim email ke %s: %s", to, e)
        raise MailError("email kode tidak bisa dikirim; coba lagi nanti") from e


def send_code(to: str, code: str, minutes: int) -> None:
    send(to, f"Kode masuk Vesper: {code}",
         f"Salam hangat,\n\nBerikut kode masuk Vesper Anda:\n\n    {code}\n\n"
         f"Kode ini berlaku {minutes} menit dan hanya dapat dipakai sekali. "
         "Abaikan email ini bila Anda tidak meminta kode.\n\n— Vesper")
