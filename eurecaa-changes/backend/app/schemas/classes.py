from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import settings
from app.integrations.video import MEETING_URL_HELP, is_valid_meeting_url
from app.schemas.common import Language, SkillName, Txt


def _aware(v: dt.datetime) -> dt.datetime:
    if v.tzinfo is None:
        raise ValueError("Date/time must include a timezone offset, e.g. 2026-12-05T18:00:00+05:30")
    return v.astimezone(dt.timezone.utc)


class _ClassFields(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    @field_validator("price", check_fields=False)
    @classmethod
    def _price(cls, v):
        if v is None:
            return v
        if v < Decimal(settings.MIN_CLASS_PRICE_INR) or v > Decimal(settings.MAX_CLASS_PRICE_INR):
            raise ValueError(f"Price must be between ₹{settings.MIN_CLASS_PRICE_INR} and ₹{settings.MAX_CLASS_PRICE_INR}")
        if v.as_tuple().exponent < -2:
            raise ValueError("Price can have at most two decimal places")
        return v

    @field_validator("meeting_url", "calendar_url", check_fields=False)
    @classmethod
    def _url(cls, v, info):
        if v in (None, ""):
            return None
        if info.field_name == "meeting_url" and not is_valid_meeting_url(v):
            raise ValueError(MEETING_URL_HELP)
        if not v.startswith("https://") or len(v) > 500:
            raise ValueError("Enter a valid https:// link")
        return v


class ClassCreate(_ClassFields):
    title: Txt(6, 200)
    description: Txt(20, 5000)
    skill: SkillName
    language: Language = "English"
    price: Decimal
    duration_minutes: int = Field(default=settings.DEFAULT_CLASS_DURATION_MINUTES, ge=15, le=480)
    # Available seats: required, 1..MAX_CLASS_CAPACITY (10). "Unlimited" is not allowed.
    capacity: int = Field(ge=1, le=settings.MAX_CLASS_CAPACITY, validation_alias=AliasChoices("capacity", "seats"))
    # Sessions: 1..MAX_CLASS_SESSIONS (10). Left out, it is derived from the session times (at least 1).
    sessions_count: int | None = Field(default=None, ge=1, le=settings.MAX_CLASS_SESSIONS,
                                       validation_alias=AliasChoices("sessions_count", "sessions"))
    schedule_text: str | None = Field(default=None, max_length=200,
                                      validation_alias=AliasChoices("schedule_text", "when_text"))
    first_session_at: dt.datetime | None = None  # weekly repeat for `sessions_count` sessions
    session_times: list[dt.datetime] | None = Field(default=None, max_length=settings.MAX_CLASS_SESSIONS)
    meeting_url: str | None = Field(default=None, validation_alias=AliasChoices("meeting_url", "meet"))
    calendar_url: str | None = Field(default=None, validation_alias=AliasChoices("calendar_url", "calendar"))
    publish: bool = True

    @field_validator("first_session_at")
    @classmethod
    def _first(cls, v):
        return _aware(v) if v else v

    @field_validator("session_times")
    @classmethod
    def _times(cls, v):
        return sorted({_aware(x) for x in v}) if v else v

    @model_validator(mode="after")
    def _schedule(self):
        if self.session_times and self.first_session_at:
            raise ValueError("Provide either session_times or first_session_at, not both")
        if self.publish and not (self.session_times or self.first_session_at):
            raise ValueError("A first session date/time is required to publish a class")
        if self.publish and settings.meeting_link_required and not self.meeting_url:
            raise ValueError("Add your Google Meet link to publish this class (you can save a draft without it)")
        now = dt.datetime.now(dt.timezone.utc)
        for t in (self.session_times or []) + ([self.first_session_at] if self.first_session_at else []):
            if t <= now:
                raise ValueError("Session times must be in the future")
        return self


class ClassUpdate(_ClassFields):
    title: Txt(6, 200) | None = None
    description: Txt(20, 5000) | None = None
    skill: SkillName | None = None
    language: Language | None = None
    price: Decimal | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=480)
    capacity: int | None = Field(default=None, ge=1, le=settings.MAX_CLASS_CAPACITY,
                                 validation_alias=AliasChoices("capacity", "seats"))
    schedule_text: str | None = Field(default=None, max_length=200,
                                      validation_alias=AliasChoices("schedule_text", "when_text"))
    meeting_url: str | None = Field(default=None, validation_alias=AliasChoices("meeting_url", "meet"))
    calendar_url: str | None = Field(default=None, validation_alias=AliasChoices("calendar_url", "calendar"))


class ScheduleIn(BaseModel):
    starts_at: dt.datetime

    @field_validator("starts_at")
    @classmethod
    def _future(cls, v):
        v = _aware(v)
        if v <= dt.datetime.now(dt.timezone.utc):
            raise ValueError("Session time must be in the future")
        return v


class CancelIn(BaseModel):
    reason: Txt(3, 300)


class SessionUpdate(BaseModel):
    starts_at: dt.datetime | None = None
    meeting_url: str | None = None

    @field_validator("starts_at")
    @classmethod
    def _future(cls, v):
        if v is None:
            return v
        v = _aware(v)
        if v <= dt.datetime.now(dt.timezone.utc):
            raise ValueError("Session time must be in the future")
        return v

    @field_validator("meeting_url")
    @classmethod
    def _url(cls, v):
        if v and not is_valid_meeting_url(v):
            raise ValueError(MEETING_URL_HELP)
        return v or None


class ClassQuery(BaseModel):
    q: str | None = None
    skill: str | None = None
    category: str | None = None
    language: str | None = None
    teacher: str | None = None
    teacher_id: str | None = None
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    sort: Literal["newest", "price_asc", "price_desc", "rating", "popular", "soonest"] = "newest"
