from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFound
from app.deps import current_user
from app.models import Class, ClassStatus, ReviewStatus, Review, TeacherProfile, User, UserProfile
from app.schemas.auth import TeacherApplicationIn
from app.schemas.common import make_page, pagination
from app.services import auth as auth_svc
from app.services.classes import class_select, row_to_dict

router = APIRouter(prefix="/teachers", tags=["teachers"])


def application_to_dict(tp: TeacherProfile) -> dict:
    return {"id": tp.id, "status": tp.status.value, "institution": tp.institution, "designation": tp.designation,
            "qualifications": tp.qualifications, "intended_skills": tp.intended_skills,
            "faculty_email": tp.faculty_email, "rejection_reason": tp.rejection_reason,
            "applied_at": tp.applied_at, "reviewed_at": tp.reviewed_at}


@router.post("/apply", status_code=status.HTTP_201_CREATED, summary="Apply (or re-apply) to teach")
def apply(data: TeacherApplicationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    tp = auth_svc.submit_teacher_application(db, user, data)
    return application_to_dict(tp)


@router.get("/application", summary="My teacher application status")
def my_application(user: User = Depends(current_user)):
    if not user.teacher_profile:
        return {"status": "none"}
    return application_to_dict(user.teacher_profile)


@router.get("", summary="Approved teachers")
def list_teachers(q: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(12, ge=1, le=50),
                  db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size, 50)
    stmt = (select(TeacherProfile, User, UserProfile).join(User, User.id == TeacherProfile.user_id)
            .join(UserProfile, UserProfile.user_id == User.id)
            .where(TeacherProfile.status == ReviewStatus.APPROVED, User.account_status == "active"))
    if q:
        stmt = stmt.where(User.full_name.ilike(f"%{q.strip()}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(User.full_name).limit(page_size).offset(offset)).all()
    return make_page([_teacher_summary(db, tp, u, p) for tp, u, p in rows], total, page, page_size)


def _teacher_summary(db: Session, tp: TeacherProfile, u: User, p: UserProfile) -> dict:
    avg, cnt = db.execute(select(func.round(func.avg(Review.rating), 1), func.count()).where(Review.teacher_id == tp.id)).one()
    classes = db.scalar(select(func.count()).select_from(Class).where(Class.teacher_id == tp.id,
                                                                      Class.status == ClassStatus.PUBLISHED)) or 0
    return {"id": tp.id, "user_id": u.id, "name": u.full_name, "college": p.college, "institution": tp.institution,
            "designation": tp.designation, "bio": p.bio,
            "photo_url": f"/api/v1/profiles/{u.id}/photo" if p.photo_key else None,
            "rating": float(avg) if avg is not None else None, "review_count": cnt, "published_classes": classes}


@router.get("/{teacher_id}", summary="Public educator profile with their published classes")
def teacher_profile(teacher_id: uuid.UUID, db: Session = Depends(get_db)):
    tp = db.get(TeacherProfile, teacher_id)
    if not tp or tp.status != ReviewStatus.APPROVED or tp.user.account_status.value != "active":
        raise NotFound("Educator not found")
    out = _teacher_summary(db, tp, tp.user, tp.user.profile)
    out["languages"] = tp.user.profile.preferred_languages
    out["skills"] = [s.skill.name for s in tp.user.skills if s.kind.value == "teach"]
    rows = db.execute(class_select().where(Class.teacher_id == tp.id, Class.status == ClassStatus.PUBLISHED)
                      .order_by(Class.created_at.desc())).all()
    out["classes"] = [row_to_dict(r) for r in rows]
    return out
