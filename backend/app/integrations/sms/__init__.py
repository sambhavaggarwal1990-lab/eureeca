"""Optional SMS channel (SRS 3.7: optional). Only `console`/`none` exist today; a real
provider (MSG91, Twilio, ...) can be added behind `send_sms` without touching callers."""
from __future__ import annotations

import logging

from app.core.config import settings

log = logging.getLogger("eurecaa.sms")
OUTBOX: list[dict] = []


def sms_enabled() -> bool:
    return settings.SMS_PROVIDER.lower() != "none"


def send_sms(phone: str, text: str) -> None:
    provider = settings.SMS_PROVIDER.lower()
    if provider == "console":
        OUTBOX.append({"to": phone, "text": text})
        del OUTBOX[:-200]
        log.info("[sms:console] to=%s %s", phone, text)
        return
    raise RuntimeError(f"SMS provider '{provider}' is not implemented")
