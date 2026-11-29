from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import StrEnum, Timestamps, UUIDPk, enum_values


class AccountStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"  # nothing submitted / OTP not done
    PENDING = "pending"  # document awaiting admin review
    APPROVED = "approved"
    REJECTED = "rejected"


class VerificationMethod(StrEnum):
    COLLEGE_EMAIL = "college_email"
    DOCUMENT = "document"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class DocType(StrEnum):
    FEE_SLIP = "fee_slip"
    ID_CARD = "id_card"
    FACULTY_ID = "faculty_id"
    SUPPORTING = "supporting"


class DocPurpose(StrEnum):
    STUDENT_VERIFICATION = "student_verification"
    TEACHER_APPLICATION = "teacher_application"


def _enum(cls, name):
    return SAEnum(cls, name=name, native_enum=False, length=32, create_constraint=True,
                  values_callable=enum_values, validate_strings=True)


class User(Base, UUIDPk, Timestamps):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(15))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    account_status: Mapped[AccountStatus] = mapped_column(
        _enum(AccountStatus, "account_status"), default=AccountStatus.ACTIVE, index=True)
    status_reason: Mapped[str | None] = mapped_column(String(500))

    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    email_verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    verification_method: Mapped[VerificationMethod | None] = mapped_column(
        _enum(VerificationMethod, "verification_method"))
    verification_status: Mapped[VerificationStatus] = mapped_column(
        _enum(VerificationStatus, "verification_status"), default=VerificationStatus.UNVERIFIED, index=True)
    verification_reason: Mapped[str | None] = mapped_column(String(500))

    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    profile: Mapped[UserProfile | None] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    teacher_profile: Mapped[TeacherProfile | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan",
        foreign_keys="TeacherProfile.user_id")
    skills: Mapped[list[UserSkill]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserProfile(Base, UUIDPk, Timestamps):
    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    college: Mapped[str] = mapped_column(String(200))
    course: Mapped[str | None] = mapped_column(String(120))
    academic_year: Mapped[str | None] = mapped_column(String(40))
    preferred_languages: Mapped[list] = mapped_column(JSON, default=list)
    bio: Mapped[str | None] = mapped_column(Text)
    photo_key: Mapped[str | None] = mapped_column(String(255))
    photo_content_type: Mapped[str | None] = mapped_column(String(60))

    user: Mapped[User] = relationship(back_populates="profile")


class TeacherProfile(Base, UUIDPk, Timestamps):
    __tablename__ = "teacher_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    institution: Mapped[str] = mapped_column(String(200))
    designation: Mapped[str] = mapped_column(String(120))
    qualifications: Mapped[str | None] = mapped_column(Text)
    intended_skills: Mapped[list] = mapped_column(JSON, default=list)
    faculty_email: Mapped[str | None] = mapped_column(String(320))
    status: Mapped[ReviewStatus] = mapped_column(_enum(ReviewStatus, "teacher_status"),
                                                 default=ReviewStatus.PENDING, index=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500))
    applied_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    user: Mapped[User] = relationship(back_populates="teacher_profile", foreign_keys=[user_id])


class VerificationDocument(Base, UUIDPk, Timestamps):
    """Metadata only. The file lives in private storage and is only ever streamed
    to an authenticated administrator."""
    __tablename__ = "verification_documents"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[DocPurpose] = mapped_column(_enum(DocPurpose, "doc_purpose"))
    doc_type: Mapped[DocType] = mapped_column(_enum(DocType, "doc_type"))
    storage_key: Mapped[str | None] = mapped_column(String(255))  # null once purged
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[ReviewStatus] = mapped_column(_enum(ReviewStatus, "doc_status"),
                                                 default=ReviewStatus.PENDING, index=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500))
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class EmailOTP(Base, UUIDPk):
    __tablename__ = "email_otps"
    __table_args__ = (Index("ix_email_otps_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(30), default="verify_email")
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthSession(Base):
    """Server-side session record behind each JWT (revocation + idle timeout +
    sign-in activity history)."""
    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)  # = JWT jti
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


from app.models.catalog import UserSkill  # noqa: E402  (relationship target)
