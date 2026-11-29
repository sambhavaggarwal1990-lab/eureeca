from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.config import settings
from app.schemas.common import (Language, LongText, Name, Password, Phone, ShortText, SkillName, _dedupe_ci)


class TeacherApplicationIn(BaseModel):
    institution: ShortText
    designation: ShortText
    qualifications: LongText | None = None
    intended_skills: list[SkillName] = Field(default_factory=list, max_length=10)
    faculty_email: EmailStr | None = None

    @field_validator("intended_skills")
    @classmethod
    def _dedupe(cls, v):
        return _dedupe_ci(v)

    @model_validator(mode="after")
    def _need_skill(self):
        if not self.intended_skills:
            raise ValueError("List at least one skill you intend to teach")
        return self


class RegisterIn(BaseModel):
    full_name: Name
    email: EmailStr
    password: Password
    phone: Phone
    college: ShortText
    course: ShortText
    academic_year: ShortText
    preferred_languages: list[Language] = Field(default_factory=list, max_length=10)
    skills_to_learn: list[SkillName] = Field(default_factory=list, max_length=3)
    skills_to_teach: list[SkillName] = Field(default_factory=list, max_length=3)
    role: Literal["student", "teacher", "both"] = "student"
    teacher_application: TeacherApplicationIn | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v):
        return v.lower()

    @field_validator("password")
    @classmethod
    def _strength(cls, v):
        if len(v) < settings.PASSWORD_MIN_LENGTH:
            raise ValueError(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters")
        if not any(c.isalpha() for c in v) or not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one letter and one number")
        return v

    @field_validator("preferred_languages", "skills_to_learn", "skills_to_teach")
    @classmethod
    def _dedupe(cls, v):
        return _dedupe_ci(v)

    @model_validator(mode="after")
    def _teacher_fields(self):
        if self.role in ("teacher", "both") and self.teacher_application is None:
            raise ValueError("teacher_application (institution, designation, skills) is required for teachers")
        return self


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _lower(cls, v):
        return v.lower()


class VerifyEmailIn(BaseModel):
    otp: str = Field(pattern=r"^\d{4,8}$")


class UserOut(BaseModel):
    id: uuid.UUID
    name: str
    full_name: str
    email: str
    phone: str | None
    college: str | None
    course: str | None
    academic_year: str | None
    preferred_languages: list[str]
    skills_to_learn: list[str]
    skills_to_teach: list[str]
    bio: str | None = None
    photo_url: str | None
    role: Literal["student", "both", "admin"]
    roles: list[str]
    teach_status: Literal["none", "pending", "approved", "rejected"]
    teacher_id: uuid.UUID | None = None
    email_verified: bool
    verification_method: str | None
    verification_status: str
    verification_reason: str | None
    can_book: bool
    account_status: str


class AuthOut(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: str
    user: UserOut
    verification: dict | None = None
