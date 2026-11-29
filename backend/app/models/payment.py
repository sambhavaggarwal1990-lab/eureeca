from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Text,
                        UniqueConstraint, func)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import StrEnum, Timestamps, UUIDPk, enum_values


class PaymentStatus(StrEnum):
    CREATED = "created"  # order created, customer has not paid yet
    PENDING = "pending"  # gateway reports processing
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"  # abandoned (booking cancelled / expired)
    REFUND_PENDING = "refund_pending"
    REFUNDED = "refunded"


class LedgerEntryType(StrEnum):
    CHARGE = "charge"  # money in from the student
    COMMISSION = "commission"  # platform revenue
    TAX = "tax"  # tax allocation
    TEACHER_EARNING = "teacher_earning"  # owed to the teacher


class LedgerKind(StrEnum):
    PAYMENT = "payment"
    REFUND = "refund"


class PayoutStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"


class Payment(Base, UUIDPk, Timestamps):
    """One payment *attempt* for an enrollment. An enrollment may have several
    attempts (failures/retries) but at most one `succeeded`."""
    __tablename__ = "payments"
    __table_args__ = (
        Index("uq_payments_one_success_per_enrollment", "enrollment_id", unique=True,
              postgresql_where="status = 'succeeded'", sqlite_where="status = 'succeeded'"),
        UniqueConstraint("provider", "provider_order_id", name="uq_payments_provider_order"),
        UniqueConstraint("provider", "provider_payment_id", name="uq_payments_provider_payment"),
        CheckConstraint("gross_amount > 0", name="gross_positive"),
        CheckConstraint("teacher_payout_amount >= 0 AND teacher_payout_amount <= gross_amount - commission_amount",
                        name="split_sane"),
        Index("ix_payments_status_created", "status", "created_at"),
    )

    enrollment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("enrollments.id", ondelete="RESTRICT"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    class_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("classes.id", ondelete="RESTRICT"), index=True)
    teacher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teacher_profiles.id", ondelete="RESTRICT"), index=True)

    provider: Mapped[str] = mapped_column(String(20))
    provider_order_id: Mapped[str] = mapped_column(String(100))
    provider_payment_id: Mapped[str | None] = mapped_column(String(100))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    status: Mapped[PaymentStatus] = mapped_column(
        SAEnum(PaymentStatus, name="payment_status", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values), default=PaymentStatus.CREATED)
    failure_reason: Mapped[str | None] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(String(300))

    currency: Mapped[str] = mapped_column(String(3), default="INR")
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    commission_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))  # percent snapshot
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    tax_basis: Mapped[str] = mapped_column(String(20))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    teacher_payout_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    paid_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    refund_requested_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    refund_reference: Mapped[str | None] = mapped_column(String(100))

    enrollment: Mapped["Enrollment"] = relationship(back_populates="payments")  # noqa: F821


class PaymentWebhookEvent(Base, UUIDPk):
    """Idempotency record: a (provider, event_id) pair is processed at most once."""
    __tablename__ = "payment_webhook_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_payment_webhook_events_provider_event"),)

    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome: Mapped[str | None] = mapped_column(String(60))
    received_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TeacherPayout(Base, UUIDPk, Timestamps):
    __tablename__ = "teacher_payouts"
    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)

    teacher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teacher_profiles.id", ondelete="RESTRICT"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[PayoutStatus] = mapped_column(
        SAEnum(PayoutStatus, name="payout_status", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values), default=PayoutStatus.PENDING, index=True)
    reference: Mapped[str | None] = mapped_column(String(120))  # bank / UPI transfer reference
    notes: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    paid_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    teacher: Mapped["TeacherProfile"] = relationship()  # noqa: F821


class Transaction(Base, UUIDPk):
    """Append-only double-entry-style ledger. Amounts are signed: refunds post
    negative entries that reverse the original ones."""
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("payment_id", "entry_type", "kind", name="uq_transactions_payment_entry_kind"),
        Index("ix_transactions_teacher_unpaid", "teacher_id", "payout_id"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), index=True)
    teacher_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teacher_profiles.id", ondelete="RESTRICT"))
    entry_type: Mapped[LedgerEntryType] = mapped_column(
        SAEnum(LedgerEntryType, name="ledger_entry_type", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values))
    kind: Mapped[LedgerKind] = mapped_column(
        SAEnum(LedgerKind, name="ledger_kind", native_enum=False, length=12, create_constraint=True,
               values_callable=enum_values))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    payout_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teacher_payouts.id", ondelete="SET NULL"))
    description: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class CommissionConfig(Base, UUIDPk):
    """Versioned commission rules (SRS FR-06). Exactly one row is active."""
    __tablename__ = "commission_configs"

    threshold_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # "up to" this amount -> low rate
    rate_low_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    rate_high_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    tax_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    tax_basis: Mapped[str] = mapped_column(String(20))  # gross | commission
    tax_deducted_from_teacher: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


from app.models.booking import Enrollment  # noqa: E402,F401
