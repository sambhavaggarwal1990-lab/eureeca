from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric,
                        String, Text, UniqueConstraint, func)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import StrEnum, Timestamps, UUIDPk, enum_values


class SkillKind(StrEnum):
    LEARN = "learn"
    TEACH = "teach"


class ClassStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    UNPUBLISHED = "unpublished"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class SkillCategory(Base, UUIDPk, Timestamps):
    __tablename__ = "skill_categories"

    name: Mapped[str] = mapped_column(String(80), unique=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(300))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    skills: Mapped[list[Skill]] = relationship(back_populates="category", order_by="Skill.name")


class Skill(Base, UUIDPk, Timestamps):
    __tablename__ = "skills"

    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skill_categories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_user_submitted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    category: Mapped[SkillCategory] = relationship(back_populates="skills")


Index("uq_skills_name_lower", func.lower(Skill.name), unique=True)  # case-insensitive uniqueness


class UserSkill(Base, UUIDPk, Timestamps):
    __tablename__ = "user_skills"
    __table_args__ = (UniqueConstraint("user_id", "skill_id", "kind", name="uq_user_skills_user_skill_kind"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    kind: Mapped[SkillKind] = mapped_column(SAEnum(SkillKind, name="skill_kind", native_enum=False, length=16,
                                                   create_constraint=True, values_callable=enum_values))
    priority: Mapped[int] = mapped_column(Integer, default=1)

    user: Mapped["User"] = relationship(back_populates="skills")  # noqa: F821
    skill: Mapped[Skill] = relationship()


class Class(Base, UUIDPk, Timestamps):
    __tablename__ = "classes"
    __table_args__ = (
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("duration_minutes > 0", name="duration_positive"),
        CheckConstraint("capacity IS NULL OR capacity >= 1", name="capacity_positive"),
        CheckConstraint("sessions_count >= 1", name="sessions_positive"),
        Index("ix_classes_status_created", "status", "created_at"),
    )

    teacher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teacher_profiles.id", ondelete="RESTRICT"), index=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(40), index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    duration_minutes: Mapped[int] = mapped_column(Integer)
    capacity: Mapped[int | None] = mapped_column(Integer)
    sessions_count: Mapped[int] = mapped_column(Integer, default=1)
    schedule_text: Mapped[str | None] = mapped_column(String(200))
    # PRIVATE: only returned to the teacher and to confirmed students.
    meeting_url: Mapped[str | None] = mapped_column(String(500))
    calendar_url: Mapped[str | None] = mapped_column(String(500))
    # Images / PDFs shown with the description: [{"id", "key", "name", "content_type", "size"}].
    # Always assign a NEW list (never mutate in place) so SQLAlchemy notices the change.
    media: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    status: Mapped[ClassStatus] = mapped_column(
        SAEnum(ClassStatus, name="class_status", native_enum=False, length=20, create_constraint=True,
               values_callable=enum_values), default=ClassStatus.DRAFT)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))

    teacher: Mapped["TeacherProfile"] = relationship()  # noqa: F821
    skill: Mapped[Skill] = relationship()
    schedules: Mapped[list[ClassSchedule]] = relationship(
        back_populates="class_", cascade="all, delete-orphan", order_by="ClassSchedule.starts_at")


class ClassSchedule(Base, UUIDPk, Timestamps):
    """A teacher-chosen time slot. Each slot has exactly one Session row."""
    __tablename__ = "class_schedules"
    __table_args__ = (UniqueConstraint("class_id", "starts_at", name="uq_class_schedules_class_start"),
                      CheckConstraint("ends_at > starts_at", name="end_after_start"))

    class_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    starts_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))

    class_: Mapped[Class] = relationship(back_populates="schedules")
    session: Mapped["ClassSession"] = relationship(back_populates="schedule", uselist=False,  # noqa: F821
                                                   cascade="all, delete-orphan")
