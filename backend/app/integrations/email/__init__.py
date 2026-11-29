"""Email provider abstraction: `console` (dev: logs + in-memory outbox) or `smtp`."""
from __future__ import annotations

import logging
import smtplib
import threading
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger("eurecaa.email")

# In-memory outbox used by the console provider (tests inspect this).
OUTBOX: list[dict] = []
_outbox_lock = threading.Lock()


class EmailError(Exception):
    pass


def send_email(to: str, subject: str, text: str, html: str | None = None) -> None:
    provider = settings.EMAIL_PROVIDER.lower()
    if provider == "console":
        with _outbox_lock:
            OUTBOX.append({"to": to, "subject": subject, "text": text})
            del OUTBOX[:-500]
        log.info("[email:console] to=%s subject=%s\n%s", to, subject, text)
        return
    if provider == "smtp":
        if not settings.SMTP_HOST:
            raise EmailError("SMTP_HOST is not configured")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = settings.EMAIL_FROM, to, subject
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USERNAME:
                    smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
                smtp.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailError(str(exc)) from exc
        return
    raise EmailError(f"Unknown EMAIL_PROVIDER '{provider}'")
