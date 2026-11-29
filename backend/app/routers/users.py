from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFound
from app.deps import current_user
from app.models import ReviewStatus, SkillKind, TeacherProfile, User
from app.schemas.auth import UserOut
from app.schemas.common import Language, LongText, Name, Phone, ShortText, SkillName, _dedupe_ci
from app.services import storage
from app.services.users import set_user_skills, user_to_dict

users_router = APIRouter(prefix="/users", tags=["users"])
profiles_router = APIRouter(prefix="/profiles", tags=["profiles"])


class ProfileUpdate(BaseModel):
    full_name: Name | None = None
    phone: Phone | None = None
    college: ShortText | None = None
    course: ShortText | None = None
    academic_year: ShortText | None = None
    bio: LongText | None = Field(default=None, max_length=1000)
    preferred_languages: list[Language] | None = Field(default=None, max_length=10)
    skills_to_learn: list[SkillName] | None = Field(default=None, max_length=3)
    skills_to_teach: list[SkillName] | None = Field(default=None, max_length=3)

    @field_validator("preferred_languages", "skills_to_learn", "skills_to_teach")
    @classmethod
    def _dedupe(cls, v):
        return _dedupe_ci(v) if v is not None else v


@users_router.get("/me", response_model=UserOut)
def get_me(user: User = Depends(current_user)):
    return user_to_dict(user)


@users_router.patch("/me", response_model=UserOut)
def update_me(data: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Profile management (SRS 3.4). Email, roles and verification state can't be changed here."""
    c = data.model_dump(exclude_unset=True)
    if c.get("full_name"):
        user.full_name = c["full_name"]
    if "phone" in c and c["phone"]:
        user.phone = c["phone"]
    for f in ("college", "course", "academic_year", "bio", "preferred_languages"):
        if f in c and c[f] is not None:
            setattr(user.profile, f, c[f])
    if c.get("skills_to_learn") is not None:
        set_user_skills(db, user, SkillKind.LEARN, c["skills_to_learn"])
    if c.get("skills_to_teach") is not None:
        set_user_skills(db, user, SkillKind.TEACH, c["skills_to_teach"])
    db.commit()
    db.refresh(user)
    return user_to_dict(user)


@profiles_router.post("/me/photo", response_model=UserOut)
async def upload_photo(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    stored = await storage.save_upload(file, subdir="avatars", allowed=storage.PHOTO_TYPES, max_mb=2)
    old = user.profile.photo_key
    user.profile.photo_key, user.profile.photo_content_type = stored.key, stored.content_type
    db.commit()
    storage.delete(old)
    return user_to_dict(user)


@profiles_router.get("/{user_id}/photo", include_in_schema=True)
def get_photo(user_id: uuid.UUID, db: Session = Depends(get_db)):
    """Profile photos are intentionally public (shown on class cards); verification documents are not."""
    user = db.get(User, user_id)
    if not user or not user.profile or not user.profile.photo_key:
        raise NotFound("No photo")
    path = storage.resolve(user.profile.photo_key)
    if not path.exists():
        raise NotFound("No photo")
    return FileResponse(path, media_type=user.profile.photo_content_type,
                        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"})


@profiles_router.get("/{user_id}")
def public_profile(user_id: uuid.UUID, db: Session = Depends(get_db)):
    """Minimal public profile (no email/phone)."""
    user = db.get(User, user_id)
    if not user or user.account_status.value != "active":
        raise NotFound("Profile not found")
    tp = user.teacher_profile
    return {"id": user.id, "name": user.full_name, "college": user.profile.college if user.profile else None,
            "bio": user.profile.bio if user.profile else None,
            "photo_url": f"/api/v1/profiles/{user.id}/photo" if user.profile and user.profile.photo_key else None,
            "is_teacher": bool(tp and tp.status == ReviewStatus.APPROVED)}
