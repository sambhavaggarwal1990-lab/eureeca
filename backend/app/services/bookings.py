"""Booking / enrollment lifecycle. All state changes run in DB transactions and take
a row lock on the class so seat counting can't be raced (no overbooking)."""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.security import utcnow
from app.models import (Class, ClassSession, ClassStatus, Enrollment, EnrollmentStatus, Payment, PaymentStatus,
                        SessionStatus, TeacherProfile, User)
from app.services import payments as pay_svc
from app.services.classes import occupied_seats
from app.services.notifications import notify
from app.services.sessions import fmt_dt
from app.services.users import can_book

log = logging.getLogger("eurecaa.bookings")


def _lock_class(db: Session, class_id) -> Class:
    cls = db.scalar(select(Class).where(Class.id == class_id).with_for_update().execution_options(populate_existing=True))
    if cls is None:
        raise NotFound("Class not found")
    return cls


def next_session_start(db: Session, class_id) -> dt.datetime | None:
    return db.scalar(select(ClassSession.starts_at).where(
        ClassSession.class_id == class_id, ClassSession.status == SessionStatus.SCHEDULED,
        ClassSession.starts_at > utcnow()).order_by(ClassSession.starts_at).limit(1))


def create_booking(db: Session, student: User, class_id) -> Enrollment:
    """Reserve a seat (payment hold). Idempotent: re-booking resumes the live hold."""
    if not can_book(student):
        raise Forbidden("Complete email and student verification before booking", code="student_unverified")
    cls = _lock_class(db, class_id)  # serialises concurrent bookings of this class
    if cls.status != ClassStatus.PUBLISHED:
        raise Conflict("This class isn't open for booking", code="class_unavailable")
    teacher = db.get(TeacherProfile, cls.teacher_id)
    if teacher.user_id == student.id:
        raise Conflict("You can't enrol in your own class", code="own_class")
    if next_session_start(db, cls.id) is None:
        raise Conflict("This class has no upcoming sessions", code="class_ended")
    now = utcnow()
    existing = db.scalar(select(Enrollment).where(
        Enrollment.class_id == cls.id, Enrollment.student_id == student.id,
        Enrollment.status.in_([EnrollmentStatus.PENDING_PAYMENT, EnrollmentStatus.CONFIRMED])))
    if existing:
        if existing.status == EnrollmentStatus.CONFIRMED:
            raise Conflict("You're already enrolled in this class", code="already_enrolled")
        if existing.hold_expires_at and existing.hold_expires_at > now:  # resume checkout
            existing.hold_expires_at = now + dt.timedelta(minutes=settings.BOOKING_HOLD_MINUTES)
            db.commit()
            return existing
        _expire(db, existing)  # stale hold, release it and book afresh
        db.flush()
    if cls.capacity is not None and occupied_seats(db, cls.id) >= cls.capacity:
        raise Conflict("This class is full", code="class_full")
    enr = Enrollment(student_id=student.id, class_id=cls.id, status=EnrollmentStatus.PENDING_PAYMENT,
                     hold_expires_at=now + dt.timedelta(minutes=settings.BOOKING_HOLD_MINUTES))
    db.add(enr)
    try:
        db.commit()
    except IntegrityError as exc:  # partial unique index: duplicate active enrollment
        db.rollback()
        raise Conflict("You already have an active booking for this class", code="duplicate_enrollment") from exc
    return enr


def _expire(db: Session, enr: Enrollment) -> None:
    enr.status = EnrollmentStatus.EXPIRED
    for p in enr.payments:
        if p.status in (PaymentStatus.CREATED, PaymentStatus.PENDING):
            p.status, p.note = PaymentStatus.CANCELLED, "Booking hold expired"


def expire_stale_holds(db: Session) -> int:
    now = utcnow()
    stale = db.scalars(select(Enrollment).where(Enrollment.status == EnrollmentStatus.PENDING_PAYMENT,
                                                Enrollment.hold_expires_at <= now))
    n = 0
    for enr in stale:
        _expire(db, enr)
        n += 1
    db.commit()
    return n


def get_owned_enrollment(db: Session, user: User, enrollment_id, *, lock: bool = False) -> Enrollment:
    stmt = select(Enrollment).where(Enrollment.id == enrollment_id).execution_options(populate_existing=True)
    if lock:
        stmt = stmt.with_for_update()
    enr = db.scalar(stmt)
    if enr is None or enr.student_id != user.id:  # 404, not 403: don't confirm existence of others' bookings
        raise NotFound("Booking not found")
    return enr


def cancel_booking(db: Session, user: User, enrollment_id, reason: str | None = None) -> Enrollment:
    enr = get_owned_enrollment(db, user, enrollment_id, lock=True)
    cls = db.get(Class, enr.class_id)
    now = utcnow()
    if enr.status == EnrollmentStatus.PENDING_PAYMENT:
        enr.status, enr.cancelled_at, enr.cancel_reason = EnrollmentStatus.CANCELLED, now, reason or "Cancelled by student"
        for p in enr.payments:
            if p.status in (PaymentStatus.CREATED, PaymentStatus.PENDING):
                p.status, p.note = PaymentStatus.CANCELLED, "Booking cancelled"
        db.commit()
        return enr
    if enr.status != EnrollmentStatus.CONFIRMED:
        raise Conflict("This booking is already closed", code="booking_closed")
    nxt = next_session_start(db, cls.id)
    cutoff = dt.timedelta(hours=settings.REFUND_CUTOFF_HOURS)
    if nxt is not None and nxt - now < cutoff:
        raise Conflict(f"Bookings can only be cancelled at least {settings.REFUND_CUTOFF_HOURS} hours before the next "
                       "session. Please contact support.", code="cancellation_window_closed")
    enr.status, enr.cancelled_at, enr.cancel_reason = EnrollmentStatus.CANCELLED, now, reason or "Cancelled by student"
    paid = next((p for p in enr.payments if p.status == PaymentStatus.SUCCEEDED), None)
    if paid:
        pay_svc.request_refund(db, paid, "Cancelled by student")
    teacher_user = db.get(User, db.get(TeacherProfile, cls.teacher_id).user_id)
    notify(db, teacher_user, "booking_cancelled", "A student cancelled",
           f"{user.full_name} cancelled their enrolment in “{cls.title}”.", "/dashboard")
    notify(db, user, "booking_cancelled", "Booking cancelled",
           f"Your enrolment in “{cls.title}” was cancelled."
           + (" A refund has been queued and will be processed by our team." if paid else ""), "/dashboard")
    db.commit()
    return enr


def cancel_class(db: Session, cls: Class, reason: str, *, by: str) -> None:
    """Cancel a class: close all enrollments, queue refunds, cancel sessions, notify students."""
    cls = _lock_class(db, cls.id)
    if cls.status in (ClassStatus.CANCELLED, ClassStatus.COMPLETED):
        raise Conflict(f"This class is already {cls.status.value}")
    now = utcnow()
    cls.status, cls.cancelled_at, cls.cancel_reason = ClassStatus.CANCELLED, now, reason
    for sess in db.scalars(select(ClassSession).where(ClassSession.class_id == cls.id,
                                                      ClassSession.status == SessionStatus.SCHEDULED)):
        sess.status, sess.cancel_reason = SessionStatus.CANCELLED, reason
    for enr in db.scalars(select(Enrollment).where(Enrollment.class_id == cls.id, Enrollment.status.in_(
            [EnrollmentStatus.CONFIRMED, EnrollmentStatus.PENDING_PAYMENT])).with_for_update()):
        was_confirmed = enr.status == EnrollmentStatus.CONFIRMED
        enr.status, enr.cancelled_at, enr.cancel_reason = EnrollmentStatus.CANCELLED, now, f"Class cancelled: {reason}"
        for p in enr.payments:
            if p.status in (PaymentStatus.CREATED, PaymentStatus.PENDING):
                p.status, p.note = PaymentStatus.CANCELLED, "Class cancelled"
            elif p.status == PaymentStatus.SUCCEEDED:
                pay_svc.request_refund(db, p, "Class cancelled")
        if was_confirmed:
            student = db.get(User, enr.student_id)
            notify(db, student, "class_cancelled", "A class you joined was cancelled",
                   f"“{cls.title}” was cancelled ({reason}). Your payment will be refunded in full.", "/dashboard", sms=True)
    db.commit()
