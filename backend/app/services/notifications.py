"""In-app + email (+ optional SMS) notifications.

`notify()` only writes rows (inside the caller's transaction, so a notification is
never sent for work that rolled back). Delivery is done by `dispatch_pending()`,
called by the background scheduler. OTP emails are sent directly by the auth service.
"""
from __future__ import annotations

import logging

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import utcnow
from app.integrations.email import EmailError, send_email
from app.integrations.sms import send_sms, sms_enabled
from app.models import Notification, User

log = logging.getLogger("eurecaa.notifications")


def notify(db: Session, user: User, type_: str, title: str, body: str, link: str | None = None, *,
           email: bool = True, sms: bool = False, dedupe_key: str | None = None) -> Notification | None:
    if dedupe_key and db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key)):
        return None
    n = Notification(
        user_id=user.id, type=type_, title=title[:200], body=body, link=link, dedupe_key=dedupe_key,
        email_status="pending" if email else "skipped",
        sms_status="pending" if (sms and sms_enabled() and user.phone) else "skipped")
    try:
        with db.begin_nested():
            db.add(n)
            db.flush()
    except IntegrityError:  # concurrent worker created the same dedupe_key
        return None
    return n


def dispatch_pending(db: Session, limit: int = 100) -> int:
    """Send queued emails/SMS. Safe to run on several instances (SKIP LOCKED)."""
    stmt = (select(Notification).where((Notification.email_status == "pending") | (Notification.sms_status == "pending"))
            .order_by(Notification.created_at).limit(limit))
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    sent = 0
    for n in db.scalars(stmt):
        user = db.get(User, n.user_id)
        if n.email_status == "pending":
            try:
                text = n.body + (f"\n\n{_abs(n.link)}" if n.link else "")
                send_email(user.email, n.title, text + "\n\n— Team EURECAA")
                n.email_status, n.email_sent_at, n.email_error = "sent", utcnow(), None
                sent += 1
            except (EmailError, Exception) as exc:  # noqa: BLE001 - never let one bad email stop the batch
                n.email_status, n.email_error = "failed", str(exc)[:300]
                log.warning("email to %s failed: %s", user.email, exc)
        if n.sms_status == "pending":
            try:
                send_sms(user.phone, f"{n.title}: {n.body}"[:300])
                n.sms_status = "sent"
            except Exception as exc:  # noqa: BLE001
                n.sms_status = "failed"
                log.warning("sms failed: %s", exc)
    db.commit()
    return sent


def _abs(link: str) -> str:
    from app.core.config import settings
    return link if link.startswith("http") else settings.FRONTEND_URL.rstrip("/") + link


def unread_count(db: Session, user_id) -> int:
    return db.scalar(select(func.count()).select_from(Notification)
                     .where(Notification.user_id == user_id, Notification.is_read.is_(False))) or 0


def mark_all_read(db: Session, user_id) -> int:
    res = db.execute(update(Notification).where(Notification.user_id == user_id, Notification.is_read.is_(False))
                     .values(is_read=True, read_at=utcnow()))
    db.commit()
    return res.rowcount or 0
