"""Payment orchestration: orders, signature-verified confirmation, idempotent webhook
processing, ledger, refunds.

Invariants
* The frontend is never trusted: an enrollment is only confirmed from a payment
  event whose HMAC signature was verified server-side (webhook or checkout callback).
* A (provider, event_id) pair is processed at most once (unique index), and state
  transitions are idempotent, so webhook retries cannot double-confirm or double-book.
* At most one `succeeded` payment per enrollment (partial unique index). A second
  successful charge for the same enrollment is auto-queued for refund.
* Lock order is always class -> enrollment -> payment (also used by cancel_class).
"""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, Conflict, NotFound, Unauthorized, Unprocessable
from app.core.security import utcnow
from app.integrations.payments import PaymentProviderError, get_payment_provider
from app.integrations.payments.base import ProviderEvent
from app.integrations.payments.mock import MockPaymentProvider
from app.models import (Class, ClassStatus, Enrollment, EnrollmentStatus, LedgerEntryType, LedgerKind, Payment,
                        PaymentStatus, PaymentWebhookEvent, TeacherProfile, Transaction, User)
from app.services.classes import occupied_seats
from app.services.commission import calculate_split, get_active_rules
from app.services.notifications import notify
from app.services.sessions import fmt_dt

log = logging.getLogger("eurecaa.payments")
TERMINAL_OK = (PaymentStatus.SUCCEEDED, PaymentStatus.REFUND_PENDING, PaymentStatus.REFUNDED)


class GatewayError(AppError):
    status_code, code = 502, "payment_gateway_error"


def to_paise(amount: Decimal) -> int:
    return int((Decimal(amount) * 100).to_integral_value())


def checkout_data(payment: Payment) -> dict:
    data = {"provider": payment.provider, "order_id": payment.provider_order_id,
            "amount": to_paise(payment.gross_amount), "currency": payment.currency, "is_mock": payment.is_mock,
            "payment_id": payment.id}
    if payment.provider == "razorpay":
        data["key_id"] = settings.RAZORPAY_KEY_ID
    else:
        data["notice"] = "TEST MODE: no real money is charged. This simulates a payment gateway."
    return data


# ---- creating attempts --------------------------------------------------------------------------
def create_attempt(db: Session, enr: Enrollment) -> Payment:
    """Create (or reuse the live) payment order for a pending booking."""
    now = utcnow()
    if enr.status != EnrollmentStatus.PENDING_PAYMENT:
        raise Conflict("This booking isn't awaiting payment", code="not_pending_payment")
    if enr.hold_expires_at is None or enr.hold_expires_at <= now:
        raise Conflict("Your seat reservation expired. Please book again.", code="hold_expired")
    live = next((p for p in reversed(enr.payments) if p.status in (PaymentStatus.CREATED, PaymentStatus.PENDING)), None)
    if live:
        return live
    if any(p.status in TERMINAL_OK for p in enr.payments):
        raise Conflict("This booking has already been paid", code="already_paid")
    cls = db.get(Class, enr.class_id)
    split = calculate_split(cls.price, get_active_rules(db))
    provider = get_payment_provider()
    try:
        order = provider.create_order(amount_paise=to_paise(split.gross), currency=settings.CURRENCY,
                                      receipt=f"enr_{enr.id.hex[:24]}",
                                      notes={"enrollment_id": str(enr.id), "class_id": str(cls.id)})
    except PaymentProviderError as exc:
        log.error("create_order failed: %s", exc)
        raise GatewayError("The payment gateway is unavailable right now. Please try again.") from exc
    payment = Payment(
        enrollment_id=enr.id, student_id=enr.student_id, class_id=cls.id, teacher_id=cls.teacher_id,
        provider=provider.name, provider_order_id=order.order_id, is_mock=provider.is_mock,
        status=PaymentStatus.CREATED, currency=settings.CURRENCY, gross_amount=split.gross,
        commission_rate=split.commission_rate, commission_amount=split.commission_amount, tax_rate=split.tax_rate,
        tax_basis=split.tax_basis, tax_amount=split.tax_amount, teacher_payout_amount=split.teacher_payout)
    db.add(payment)
    db.commit()
    db.refresh(enr)
    return payment


# ---- event handling (single path for webhook, client verify, mock simulate) ---------------------
def process_webhook(db: Session, provider_name: str, body: bytes, headers) -> dict:
    if provider_name != settings.PAYMENT_PROVIDER.lower():
        raise NotFound("Unknown payment provider")
    provider = get_payment_provider(provider_name)
    lower = {k.lower(): v for k, v in headers.items()}
    if not provider.verify_webhook(body=body, headers=lower):
        raise Unauthorized("Invalid webhook signature", code="bad_signature")
    try:
        event = provider.parse_webhook(body=body, headers=lower)
    except PaymentProviderError as exc:
        raise Unprocessable(str(exc)) from exc
    outcome = handle_event(db, provider_name, event)
    return {"status": "ok", "outcome": outcome}


def handle_event(db: Session, provider_name: str, event: ProviderEvent) -> str:
    # 1) idempotency record, in the same transaction as the state change
    try:
        with db.begin_nested():
            db.add(PaymentWebhookEvent(provider=provider_name, event_id=event.event_id, event_type=event.type,
                                       payload=event.raw or {}))
            db.flush()
    except IntegrityError:
        db.rollback()
        return "duplicate_event"
    if event.type == "ignored" or not event.order_id:
        db.commit()
        return "ignored"
    probe = db.scalar(select(Payment).where(Payment.provider == provider_name,
                                            Payment.provider_order_id == event.order_id))
    if probe is None:
        db.commit()
        log.warning("webhook for unknown order %s", event.order_id)
        return "unknown_order"
    # 2) lock class -> enrollment -> payment
    fresh = {"populate_existing": True}  # re-read row state after acquiring the lock
    cls = db.scalar(select(Class).where(Class.id == probe.class_id).with_for_update().execution_options(**fresh))
    enr = db.scalar(select(Enrollment).where(Enrollment.id == probe.enrollment_id).with_for_update()
                    .execution_options(**fresh))
    payment = db.scalar(select(Payment).where(Payment.id == probe.id).with_for_update().execution_options(**fresh))
    db.refresh(enr)
    if event.type == "payment.succeeded":
        outcome = _on_success(db, cls, enr, payment, event)
    elif event.type == "payment.failed":
        outcome = _on_failure(db, enr, payment, event)
    elif event.type == "payment.pending":
        if payment.status == PaymentStatus.CREATED:
            payment.status = PaymentStatus.PENDING
        outcome = "pending"
    else:
        outcome = "ignored"
    ev = db.scalar(select(PaymentWebhookEvent).where(PaymentWebhookEvent.provider == provider_name,
                                                     PaymentWebhookEvent.event_id == event.event_id))
    if ev:
        ev.outcome = outcome
    db.commit()
    return outcome


def _on_success(db: Session, cls: Class, enr: Enrollment, payment: Payment, event: ProviderEvent) -> str:
    if payment.status in TERMINAL_OK:
        return "already_succeeded"
    if event.amount_paise is not None and event.amount_paise != to_paise(payment.gross_amount):
        payment.note = f"Amount mismatch: gateway reported {event.amount_paise} paise"[:300]
        log.error("amount mismatch on payment %s", payment.id)
        return "amount_mismatch"
    now = utcnow()
    student = db.get(User, enr.student_id)
    already_paid = any(p.status in TERMINAL_OK and p.id != payment.id for p in enr.payments)
    payment.provider_payment_id = event.payment_id or payment.provider_payment_id
    payment.paid_at, payment.failure_reason = now, None

    if already_paid:  # duplicate charge: never double-enrol, queue a refund
        _refund_unfulfilled(db, payment, "Duplicate payment for an already-paid booking")
        notify(db, student, "payment_refund_queued", "Duplicate payment detected",
               f"We received a second payment for “{cls.title}”. It will be refunded.", "/dashboard", sms=True)
        return "duplicate_payment_refunded"

    seat_ok = enr.status == EnrollmentStatus.PENDING_PAYMENT and enr.hold_expires_at and enr.hold_expires_at > now
    if not seat_ok and enr.status in (EnrollmentStatus.PENDING_PAYMENT, EnrollmentStatus.EXPIRED):
        # paid after the hold lapsed: honour it only if a seat is still free
        seat_ok = (cls.status == ClassStatus.PUBLISHED
                   and (cls.capacity is None or occupied_seats(db, cls.id) < cls.capacity))
    if not seat_ok:
        _refund_unfulfilled(db, payment, "Paid after the booking was cancelled/expired and no seat was available")
        notify(db, student, "payment_refund_queued", "Payment received but booking couldn't be confirmed",
               f"We received your payment for “{cls.title}” but your seat could no longer be held "
               "(booking expired, cancelled or class full). The amount will be refunded.", "/dashboard", sms=True)
        return "paid_but_unfulfilled_refund"

    payment.status = PaymentStatus.SUCCEEDED
    enr.status, enr.confirmed_at, enr.hold_expires_at = EnrollmentStatus.CONFIRMED, now, None
    db.flush()
    _post_ledger(db, payment, LedgerKind.PAYMENT, 1)
    teacher_user = db.get(User, db.get(TeacherProfile, cls.teacher_id).user_id)
    notify(db, student, "payment_success", "Payment received",
           f"We received ₹{payment.gross_amount} for “{cls.title}”. Receipt: {payment.id.hex[:12].upper()}.", "/dashboard", sms=True)
    notify(db, student, "booking_confirmed", "Booking confirmed",
           f"You're enrolled in “{cls.title}”. Your joining link is available on your dashboard.", "/dashboard")
    notify(db, teacher_user, "new_enrollment", "New student enrolled",
           f"{student.full_name} enrolled in “{cls.title}”.", "/dashboard")
    return "confirmed"


def _on_failure(db: Session, enr: Enrollment, payment: Payment, event: ProviderEvent) -> str:
    if payment.status in TERMINAL_OK:
        return "ignored_already_succeeded"
    if payment.status in (PaymentStatus.CREATED, PaymentStatus.PENDING):
        payment.status = PaymentStatus.FAILED
        payment.failure_reason = (event.failure_reason or "Payment failed")[:300]
        cls = db.get(Class, enr.class_id)
        notify(db, db.get(User, enr.student_id), "payment_failed", "Payment failed",
               f"Your payment for “{cls.title}” didn't go through"
               + (f" ({payment.failure_reason})" if event.failure_reason else "")
               + ". Your seat is held for a few minutes — you can retry from your dashboard.",
               "/dashboard", sms=True)
        return "failed"
    return "ignored"


# ---- ledger ------------------------------------------------------------------------------------
def _post_ledger(db: Session, payment: Payment, kind: LedgerKind, sign: int) -> None:
    rows = [(LedgerEntryType.CHARGE, payment.gross_amount, None),
            (LedgerEntryType.COMMISSION, payment.commission_amount, None),
            (LedgerEntryType.TAX, payment.tax_amount, None),
            (LedgerEntryType.TEACHER_EARNING, payment.teacher_payout_amount, payment.teacher_id)]
    for entry_type, amount, teacher_id in rows:
        db.add(Transaction(payment_id=payment.id, teacher_id=teacher_id, entry_type=entry_type, kind=kind,
                           amount=Decimal(amount) * sign, currency=payment.currency,
                           description=f"{kind.value} {entry_type.value}"))
    db.flush()


def _refund_unfulfilled(db: Session, payment: Payment, reason: str) -> None:
    payment.status, payment.note = PaymentStatus.REFUND_PENDING, reason[:300]
    payment.refund_requested_at = utcnow()
    db.flush()
    _post_ledger(db, payment, LedgerKind.PAYMENT, 1)
    _post_ledger(db, payment, LedgerKind.REFUND, -1)


def request_refund(db: Session, payment: Payment, reason: str) -> None:
    """Queue a refund for a succeeded payment and reverse its ledger entries (caller commits)."""
    if payment.status != PaymentStatus.SUCCEEDED:
        return
    payment.status, payment.note = PaymentStatus.REFUND_PENDING, reason[:300]
    payment.refund_requested_at = utcnow()
    db.flush()
    _post_ledger(db, payment, LedgerKind.REFUND, -1)


def complete_refund(db: Session, payment: Payment, reference: str | None = None) -> Payment:
    if payment.status != PaymentStatus.REFUND_PENDING:
        raise Conflict("Only payments with a pending refund can be refunded", code="not_refundable")
    if not reference:
        if payment.provider_payment_id:
            try:
                reference = get_payment_provider(payment.provider).refund(
                    payment_id=payment.provider_payment_id, amount_paise=to_paise(payment.gross_amount),
                    notes={"payment_id": str(payment.id)})
            except PaymentProviderError as exc:
                raise GatewayError(str(exc)) from exc
        else:
            raise Unprocessable("Provide a manual refund reference for this payment")
    payment.status, payment.refunded_at, payment.refund_reference = PaymentStatus.REFUNDED, utcnow(), reference
    notify(db, db.get(User, payment.student_id), "refund_completed", "Refund processed",
           f"₹{payment.gross_amount} has been refunded (ref {reference}).", "/dashboard", sms=True)
    db.commit()
    return payment


# ---- client-side confirmation + mock helper ------------------------------------------------------
def get_owned_payment(db: Session, user: User, payment_id) -> Payment:
    payment = db.get(Payment, payment_id)
    if payment is None or payment.student_id != user.id:
        raise NotFound("Payment not found")
    return payment


def verify_client_payment(db: Session, user: User, payment_id, provider_payment_id: str, signature: str) -> Payment:
    """Checkout callback. We trust nothing the browser says except a valid gateway signature."""
    payment = get_owned_payment(db, user, payment_id)
    provider = get_payment_provider(payment.provider)
    if not provider.verify_payment_signature(order_id=payment.provider_order_id, payment_id=provider_payment_id,
                                             signature=signature):
        raise Unprocessable("Payment signature verification failed", code="bad_signature")
    handle_event(db, payment.provider, ProviderEvent(
        event_id=f"verify:{payment.id}:{provider_payment_id}", type="payment.succeeded",
        order_id=payment.provider_order_id, payment_id=provider_payment_id, amount_paise=to_paise(payment.gross_amount)))
    db.refresh(payment)
    return payment


def simulate_mock(db: Session, user: User, payment_id, outcome: str, event_id: str | None = None) -> dict:
    if settings.PAYMENT_PROVIDER.lower() != "mock":
        raise NotFound("Not found")
    payment = get_owned_payment(db, user, payment_id)
    if not payment.is_mock:
        raise Conflict("Only mock payments can be simulated")
    mock = MockPaymentProvider()
    types = {"success": "payment.succeeded", "failed": "payment.failed", "pending": "payment.pending"}
    body, headers = mock.build_event(event_type=types[outcome], order_id=payment.provider_order_id,
                                     amount_paise=to_paise(payment.gross_amount), event_id=event_id,
                                     failure_reason="Simulated failure (test mode)" if outcome == "failed" else None)
    return process_webhook(db, "mock", body, headers)


# ---- serialisation -------------------------------------------------------------------------------
def payment_to_dict(db: Session, p: Payment, *, admin: bool = False) -> dict:
    cls = db.get(Class, p.class_id)
    d = {"id": p.id, "enrollment_id": p.enrollment_id, "class_id": p.class_id, "class_title": cls.title,
         "amount": p.gross_amount, "currency": p.currency, "status": p.status.value, "provider": p.provider,
         "is_mock": p.is_mock, "failure_reason": p.failure_reason, "paid_at": p.paid_at, "created_at": p.created_at,
         "refund_requested_at": p.refund_requested_at, "refunded_at": p.refunded_at,
         "receipt_no": p.id.hex[:12].upper() if p.status in TERMINAL_OK else None}
    if admin:
        d.update({"student_id": p.student_id, "teacher_id": p.teacher_id, "provider_order_id": p.provider_order_id,
                  "provider_payment_id": p.provider_payment_id, "commission_rate": p.commission_rate,
                  "commission_amount": p.commission_amount, "tax_rate": p.tax_rate, "tax_basis": p.tax_basis,
                  "tax_amount": p.tax_amount, "teacher_payout_amount": p.teacher_payout_amount, "note": p.note,
                  "refund_reference": p.refund_reference})
    return d
