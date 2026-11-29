from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import StrEnum, Timestamps, UUIDPk, enum_values


class EnrollmentStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class SessionStatus(StrEnum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Enrollment(Base, UUIDPk, Timestamps):
    __tablename__ = "enrollments"
    __table_args__ = (
        # No duplicate *active* enrollment per student/class (cancelled/expired rows are history).
        Index("uq_enrollments_active_student_class", "student_id", "class_id", unique=True,
              postgresql_where="status IN ('pending_payment','confirmed')",
              sqlite_where="status IN ('pending_payment','confirmed')"),
        Index("ix_enrollments_class_status", "class_id", "status"),
    )

    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    class_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("classes.id", ondelete="RESTRICT"))
    status: Mapped[EnrollmentStatus] = mapped_column(
        SAEnum(EnrollmentStatus, name="enrollment_status", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values), default=EnrollmentStatus.PENDING_PAYMENT)
    hold_expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))

    student: Mapped["User"] = relationship()  # noqa: F821
    class_: Mapped["Class"] = relationship()  # noqa: F821
    payments: Mapped[list["Payment"]] = relationship(back_populates="enrollment",  # noqa: F821
                                                     order_by="Payment.created_at")


class ClassSession(Base, UUIDPk, Timestamps):
    """A concrete live session (one per ClassSchedule slot)."""
    __tablename__ = "class_sessions"
    __table_args__ = (Index("ix_class_sessions_start_status", "starts_at", "status"),
                      CheckConstraint("ends_at > starts_at", name="end_after_start"))

    class_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    schedule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("class_schedules.id", ondelete="CASCADE"), unique=True)
    starts_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus, name="session_status", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values), default=SessionStatus.SCHEDULED)
    meeting_provider: Mapped[str | None] = mapped_column(String(30))  # manual | mock | <future provider>
    meeting_url: Mapped[str | None] = mapped_column(String(500))  # PRIVATE
    meeting_ref: Mapped[str | None] = mapped_column(String(120))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))

    class_: Mapped["Class"] = relationship()  # noqa: F821
    schedule: Mapped["ClassSchedule"] = relationship(back_populates="session")  # noqa: F821


class SessionAttendance(Base, UUIDPk):
    """Recorded when an enrolled student opens the join link."""
    __tablename__ = "session_attendances"
    __table_args__ = (UniqueConstraint("session_id", "enrollment_id", name="uq_session_attendances_session_enrollment"),)

    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("class_sessions.id", ondelete="CASCADE"), index=True)
    enrollment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    joined_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


from app.models.payment import Payment  # noqa: E402,F401
