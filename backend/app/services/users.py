"""User serialisation and profile/skill helpers shared by several routers."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Unprocessable
from app.models import (AccountStatus, ReviewStatus, Skill, SkillCategory, SkillKind, TeacherProfile, User,
                        UserSkill, VerificationStatus)
from app.services.reference import slugify, unique_slug


def derive_roles(user: User) -> list[str]:
    roles = ["student"]
    tp = user.teacher_profile
    if tp and tp.status == ReviewStatus.APPROVED:
        roles.append("teacher")
    if user.is_admin:
        roles.append("admin")
    return roles


def can_book(user: User) -> bool:
    return (user.account_status == AccountStatus.ACTIVE and user.email_verified
            and user.verification_status == VerificationStatus.APPROVED)


def is_approved_teacher(user: User) -> bool:
    tp = user.teacher_profile
    return bool(tp and tp.status == ReviewStatus.APPROVED and user.account_status == AccountStatus.ACTIVE)


def user_to_dict(user: User) -> dict:
    p = user.profile
    roles = derive_roles(user)
    tp = user.teacher_profile
    return {
        "id": user.id, "name": user.full_name, "full_name": user.full_name, "email": user.email,
        "phone": user.phone, "college": p.college if p else None, "course": p.course if p else None,
        "academic_year": p.academic_year if p else None,
        "preferred_languages": list(p.preferred_languages or []) if p else [],
        "skills_to_learn": [s.skill.name for s in sorted(user.skills, key=lambda s: s.priority) if s.kind == SkillKind.LEARN],
        "skills_to_teach": [s.skill.name for s in sorted(user.skills, key=lambda s: s.priority) if s.kind == SkillKind.TEACH],
        "bio": p.bio if p else None,
        "photo_url": f"/api/v1/profiles/{user.id}/photo" if p and p.photo_key else None,
        "role": "admin" if user.is_admin else ("both" if "teacher" in roles else "student"),
        "roles": roles, "teach_status": tp.status.value if tp else "none",
        "teacher_id": tp.id if tp and tp.status == ReviewStatus.APPROVED else None,
        "email_verified": user.email_verified,
        "verification_method": user.verification_method.value if user.verification_method else None,
        "verification_status": user.verification_status.value, "verification_reason": user.verification_reason,
        "can_book": can_book(user), "account_status": user.account_status.value,
    }


def get_or_create_skill(db: Session, name: str) -> Skill:
    skill = db.scalar(select(Skill).where(func.lower(Skill.name) == name.strip().lower()))
    if skill:
        if not skill.is_active:
            raise Unprocessable(f"The skill '{skill.name}' is not available")
        return skill
    other = db.scalar(select(SkillCategory).where(func.lower(SkillCategory.name) == "other"))
    if other is None:
        other = SkillCategory(name="Other", slug="other", sort_order=99)
        db.add(other)
        db.flush()
    skill = Skill(category_id=other.id, name=name.strip(), slug=unique_slug(db, Skill, name), is_user_submitted=True)
    db.add(skill)
    db.flush()
    return skill


def set_user_skills(db: Session, user: User, kind: SkillKind, names: list[str]) -> None:
    """Replace the user's top-N (<=3, FR-08) skills of one kind."""
    if len(names) > 3:
        raise Unprocessable("You can list at most three skills")
    for existing in [s for s in user.skills if s.kind == kind]:
        user.skills.remove(existing)
    db.flush()
    for i, name in enumerate(names, start=1):
        user.skills.append(UserSkill(skill=get_or_create_skill(db, name), kind=kind, priority=i))
    db.flush()


def load_user(db: Session, user_id) -> User | None:
    return db.get(User, user_id)
