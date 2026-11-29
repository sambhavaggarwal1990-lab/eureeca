"""Idempotent seed of reference data (categories, skills, commission config, optional admin)."""
from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, utcnow
from app.models import (AccountStatus, Skill, SkillCategory, User, UserProfile, VerificationMethod,
                        VerificationStatus)
from app.services.commission import get_active_config

LANGUAGES = ["English", "Hindi", "Hinglish", "Marathi", "Bengali", "Tamil", "Telugu", "Gujarati",
             "Kannada", "Malayalam", "Punjabi", "Urdu"]

# The first eight skills are exactly the list the existing UI hard-coded.
DEFAULT_CATALOG = {
    "Technology": ["Python", "Generative AI", "Web development", "Git & GitHub", "Excel"],
    "Design & Media": ["Design", "Video editing"],
    "Career & Communication": ["Career", "Public speaking", "Negotiation"],
    "Other": ["Other"],
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "item"


def unique_slug(db: Session, model, base: str) -> str:
    slug, n = slugify(base), 2
    while db.scalar(select(model.id).where(model.slug == slug)):
        slug = f"{slugify(base)}-{n}"
        n += 1
    return slug


def seed_reference_data(db: Session) -> None:
    for order, (cat_name, skills) in enumerate(DEFAULT_CATALOG.items()):
        cat = db.scalar(select(SkillCategory).where(func.lower(SkillCategory.name) == cat_name.lower()))
        if not cat:
            cat = SkillCategory(name=cat_name, slug=slugify(cat_name), sort_order=order)
            db.add(cat)
            db.flush()
        for name in skills:
            if not db.scalar(select(Skill.id).where(func.lower(Skill.name) == name.lower())):
                db.add(Skill(category_id=cat.id, name=name, slug=unique_slug(db, Skill, name)))
    get_active_config(db)
    db.commit()


def ensure_admin(db: Session, email: str, password: str, name: str = "EURECAA Admin") -> User:
    email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(password), full_name=name)
        db.add(user)
        db.flush()
        db.add(UserProfile(user_id=user.id, college="EURECAA", preferred_languages=[]))
    user.is_admin = True
    user.account_status = AccountStatus.ACTIVE
    user.email_verified, user.email_verified_at = True, utcnow()
    user.verification_method, user.verification_status = VerificationMethod.COLLEGE_EMAIL, VerificationStatus.APPROVED
    db.commit()
    return user


def bootstrap(db: Session) -> None:
    seed_reference_data(db)
    if settings.ADMIN_EMAIL and settings.ADMIN_PASSWORD:
        if not db.scalar(select(User.id).where(User.email == settings.ADMIN_EMAIL.lower())):
            ensure_admin(db, settings.ADMIN_EMAIL, settings.ADMIN_PASSWORD, settings.ADMIN_NAME)
