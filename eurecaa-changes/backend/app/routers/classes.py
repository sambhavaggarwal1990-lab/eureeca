from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Path, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import Forbidden, NotFound
from app.deps import current_user, optional_user, require_teacher
from app.models import (Class, ClassSession, Enrollment, EnrollmentStatus, Review, SessionStatus, Skill, SkillCategory,
                        TeacherProfile, User, UserProfile)
from app.schemas.classes import CancelIn, ClassCreate, ClassQuery, ClassUpdate, ScheduleIn
from app.schemas.common import make_page, pagination
from app.services import bookings as booking_svc
from app.services import classes as svc
from app.services import sessions as sess_svc
from app.services import storage
from app.services.reference import LANGUAGES

router = APIRouter(prefix="/classes", tags=["classes"])
categories_router = APIRouter(prefix="/categories", tags=["categories"])


def _own_class(db: Session, teacher: TeacherProfile, class_id: uuid.UUID) -> Class:
    cls = db.get(Class, class_id)
    if cls is None:
        raise NotFound("Class not found")
    if cls.teacher_id != teacher.id:
        raise Forbidden("You can only manage your own classes")
    return cls


@router.get("", summary="Browse and search published classes")
def browse(q: str | None = None, skill: str | None = None, category: str | None = None, language: str | None = None,
           teacher: str | None = None, teacher_id: str | None = None, min_price: Decimal | None = Query(None, ge=0),
           max_price: Decimal | None = Query(None, ge=0),
           sort: str = Query("newest", pattern="^(newest|price_asc|price_desc|rating|popular|soonest)$"),
           page: int = Query(1, ge=1), page_size: int = Query(12, ge=1, le=50), db: Session = Depends(get_db)):
    query = ClassQuery(q=q, skill=skill, category=category, language=language, teacher=teacher, teacher_id=teacher_id,
                       min_price=min_price, max_price=max_price, sort=sort)
    page, page_size, offset = pagination(page, page_size, 50)
    items, total = svc.list_classes(db, query, page, page_size, offset)
    return make_page(items, total, page, page_size)


@router.get("/mine", summary="Classes created by the signed-in teacher")
def my_classes(teacher: TeacherProfile = Depends(require_teacher), db: Session = Depends(get_db)):
    return svc.teacher_classes(db, teacher)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create (and optionally publish) a class")
def create(data: ClassCreate, teacher: TeacherProfile = Depends(require_teacher), db: Session = Depends(get_db)):
    cls = svc.create_class(db, teacher, data)
    return svc.class_detail(db, cls.id, teacher.user)


@router.get("/{class_id}", summary="Class details (private fields only for owner / enrolled students)")
def detail(class_id: uuid.UUID, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    return svc.class_detail(db, class_id, user)


@router.patch("/{class_id}")
def update(class_id: uuid.UUID, data: ClassUpdate, teacher: TeacherProfile = Depends(require_teacher),
           db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.apply_update(db, cls, data)
    return svc.class_detail(db, cls.id, teacher.user)


@router.post("/{class_id}/publish")
def publish(class_id: uuid.UUID, teacher: TeacherProfile = Depends(require_teacher), db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.publish_class(db, cls)
    db.commit()
    return svc.class_detail(db, cls.id, teacher.user)


@router.post("/{class_id}/unpublish")
def unpublish(class_id: uuid.UUID, teacher: TeacherProfile = Depends(require_teacher), db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.unpublish_class(db, cls)
    return svc.class_detail(db, cls.id, teacher.user)


@router.post("/{class_id}/cancel", summary="Cancel the class; enrolled students are refunded and notified")
def cancel(class_id: uuid.UUID, data: CancelIn, teacher: TeacherProfile = Depends(require_teacher),
           db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    booking_svc.cancel_class(db, cls, data.reason, by="teacher")
    return svc.class_detail(db, cls.id, teacher.user)


@router.post("/{class_id}/schedules", status_code=status.HTTP_201_CREATED)
def add_schedule(class_id: uuid.UUID, data: ScheduleIn, teacher: TeacherProfile = Depends(require_teacher),
                 db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.add_schedule(db, cls, data.starts_at)
    return svc.class_detail(db, cls.id, teacher.user)


@router.post("/{class_id}/media", status_code=status.HTTP_201_CREATED,
             summary="Teacher: attach an image (PNG/JPEG/WebP) or PDF to the class description")
async def add_media(class_id: uuid.UUID, file: UploadFile = File(...), teacher: TeacherProfile = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.ensure_media_slot(cls)  # before storing anything
    stored = await storage.save_upload(file, subdir=f"class-media/{cls.id}", allowed=storage.MEDIA_TYPES,
                                       max_mb=settings.CLASS_MEDIA_MAX_MB)
    try:
        svc.add_media(db, cls, stored)
    except Exception:
        storage.delete(stored.key)  # don't leave an orphan file behind
        raise
    return svc.class_detail(db, cls.id, teacher.user)


@router.delete("/{class_id}/media/{media_id}", summary="Teacher: remove a description attachment")
def remove_media(class_id: uuid.UUID, media_id: str = Path(pattern=r"^[0-9a-f]{32}$"),
                 teacher: TeacherProfile = Depends(require_teacher), db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    svc.remove_media(db, cls, media_id)
    return svc.class_detail(db, cls.id, teacher.user)


@router.get("/{class_id}/media/{media_id}",
            summary="Description attachment (public: the id is a random 128-bit token, so drafts stay unguessable)")
def media_file(class_id: uuid.UUID, media_id: str = Path(pattern=r"^[0-9a-f]{32}$"), db: Session = Depends(get_db)):
    cls = db.get(Class, class_id)
    item = svc.find_media(cls, media_id) if cls else None
    if item is None:
        raise NotFound("Attachment not found")
    # PDFs download instead of rendering inline (the API's strict CSP would blank the browser's PDF viewer)
    return storage.file_response(item["key"], media_type=item["content_type"], filename=item["name"],
                                 download=item["content_type"] == "application/pdf",
                                 headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.get("/{class_id}/students", summary="Students enrolled in one of the teacher's classes")
def class_students(class_id: uuid.UUID, teacher: TeacherProfile = Depends(require_teacher),
                   db: Session = Depends(get_db)):
    cls = _own_class(db, teacher, class_id)
    rows = db.execute(select(Enrollment, User, UserProfile).join(User, User.id == Enrollment.student_id)
                      .join(UserProfile, UserProfile.user_id == User.id)
                      .where(Enrollment.class_id == cls.id, Enrollment.status == EnrollmentStatus.CONFIRMED)
                      .order_by(Enrollment.confirmed_at)).all()
    return [{"enrollment_id": e.id, "student_id": u.id, "name": u.full_name, "college": p.college,
             "course": p.course, "academic_year": p.academic_year, "enrolled_at": e.confirmed_at} for e, u, p in rows]


@router.get("/{class_id}/reviews", summary="Public reviews for a class")
def class_reviews(class_id: uuid.UUID, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=50),
                  db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size, 50)
    total = db.scalar(select(func.count()).select_from(Review).where(Review.class_id == class_id)) or 0
    rows = db.execute(select(Review, User).join(User, User.id == Review.student_id)
                      .where(Review.class_id == class_id).order_by(Review.created_at.desc())
                      .limit(page_size).offset(offset)).all()
    return make_page([{"id": r.id, "rating": r.rating, "text": r.text, "student": u.full_name.split()[0],
                       "created_at": r.created_at} for r, u in rows], total, page, page_size)


# ---- categories / public config ----------------------------------------------------------------------
@categories_router.get("", summary="Skill categories with their skills (for filters and forms)")
def categories(db: Session = Depends(get_db)):
    cats = db.scalars(select(SkillCategory).where(SkillCategory.is_active.is_(True))
                      .order_by(SkillCategory.sort_order, SkillCategory.name)).all()
    return [{"id": c.id, "name": c.name, "slug": c.slug, "description": c.description,
             "skills": [{"id": s.id, "name": s.name} for s in c.skills if s.is_active and not s.is_user_submitted]}
            for c in cats]


config_router = APIRouter(prefix="/config", tags=["config"])


@config_router.get("", summary="Public runtime configuration used by the frontend")
def public_config():
    return {"currency": settings.CURRENCY, "min_class_price": settings.MIN_CLASS_PRICE_INR,
            "max_class_price": settings.MAX_CLASS_PRICE_INR, "max_capacity": settings.MAX_CLASS_CAPACITY,
            "max_sessions": settings.MAX_CLASS_SESSIONS, "languages": LANGUAGES,
            "payment_provider": settings.PAYMENT_PROVIDER, "payments_are_mock": settings.PAYMENT_PROVIDER == "mock",
            "booking_hold_minutes": settings.BOOKING_HOLD_MINUTES, "refund_cutoff_hours": settings.REFUND_CUTOFF_HOURS,
            "password_min_length": settings.PASSWORD_MIN_LENGTH, "college_email_hint": ".edu / .ac.in",
            "max_upload_mb": settings.MAX_UPLOAD_MB, "max_media": settings.MAX_CLASS_MEDIA,
            "media_max_mb": settings.CLASS_MEDIA_MAX_MB, "meeting_link_required": settings.meeting_link_required}
