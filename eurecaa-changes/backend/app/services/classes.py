from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.security import utcnow
from app.models import (Class, ClassSchedule, ClassSession, ClassStatus, Enrollment, EnrollmentStatus, Review,
                        SessionStatus, Skill, SkillCategory, TeacherProfile, User, UserProfile)
from app.schemas.classes import ClassCreate, ClassQuery, ClassUpdate
from app.services import sessions as sess_svc
from app.services import storage
from app.services.storage import StoredFile
from app.services.users import get_or_create_skill

ACTIVE_HOLD = and_(Enrollment.status == EnrollmentStatus.PENDING_PAYMENT, Enrollment.hold_expires_at > func.now())


def occupied_seats(db: Session, class_id) -> int:
    """Confirmed enrollments + unexpired payment holds."""
    return db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.class_id == class_id,
        or_(Enrollment.status == EnrollmentStatus.CONFIRMED, ACTIVE_HOLD))) or 0


# ---- create / update --------------------------------------------------------------------------
def create_class(db: Session, teacher: TeacherProfile, data: ClassCreate) -> Class:
    skill = get_or_create_skill(db, data.skill)
    times = list(data.session_times or [])
    if data.first_session_at:
        n = data.sessions_count or 1
        times = [data.first_session_at + dt.timedelta(weeks=i) for i in range(n)]
    sessions_count = data.sessions_count or max(len(times), 1)
    if times and len(times) != sessions_count and data.session_times:
        sessions_count = len(times)
    cls = Class(
        teacher_id=teacher.id, skill_id=skill.id, title=data.title, description=data.description,
        language=data.language, price=data.price, duration_minutes=data.duration_minutes, capacity=data.capacity,
        sessions_count=sessions_count, schedule_text=data.schedule_text, meeting_url=data.meeting_url,
        calendar_url=data.calendar_url, status=ClassStatus.DRAFT)
    db.add(cls)
    db.flush()
    for t in times:
        sess_svc.create_schedule_with_session(db, cls, t)
    if data.publish:
        publish_class(db, cls)
    db.commit()
    return cls


def apply_update(db: Session, cls: Class, data: ClassUpdate) -> Class:
    if cls.status in (ClassStatus.CANCELLED, ClassStatus.COMPLETED):
        raise Conflict("This class can no longer be edited")
    changes = data.model_dump(exclude_unset=True)
    if "capacity" in changes and changes["capacity"] is None:
        raise Unprocessable(f"Available seats must be between 1 and {settings.MAX_CLASS_CAPACITY}")
    if ("meeting_url" in changes and not changes["meeting_url"] and settings.meeting_link_required
            and cls.status == ClassStatus.PUBLISHED):
        raise Unprocessable("A published class needs its Google Meet link. Add the link, or unpublish the class first.")
    confirmed = db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.class_id == cls.id, Enrollment.status == EnrollmentStatus.CONFIRMED)) or 0
    if "price" in changes and changes["price"] is not None and Decimal(changes["price"]) != cls.price and confirmed:
        raise Conflict("The price can't be changed once students have enrolled")
    if "capacity" in changes and changes["capacity"] is not None and changes["capacity"] < occupied_seats(db, cls.id):
        raise Conflict("Capacity can't be lower than the number of enrolled students")
    if "skill" in changes and changes["skill"]:
        cls.skill_id = get_or_create_skill(db, changes.pop("skill")).id
    changes.pop("skill", None)
    for field, value in changes.items():
        if value is None and field in ("title", "description", "language", "price", "duration_minutes"):
            continue
        setattr(cls, field, value)
    if "duration_minutes" in changes or "meeting_url" in changes:
        for sess in db.scalars(select(ClassSession).where(ClassSession.class_id == cls.id,
                                                          ClassSession.status == SessionStatus.SCHEDULED)):
            if "duration_minutes" in changes and changes["duration_minutes"]:
                sess.ends_at = sess.starts_at + dt.timedelta(minutes=cls.duration_minutes)
                sched = db.get(ClassSchedule, sess.schedule_id)
                sched.ends_at = sess.ends_at
            if "meeting_url" in changes and (cls.meeting_url or sess.meeting_provider == "manual"):
                sess_svc.assign_meeting(sess, cls)
    db.commit()
    return cls


def publish_class(db: Session, cls: Class) -> Class:
    if cls.status not in (ClassStatus.DRAFT, ClassStatus.UNPUBLISHED, ClassStatus.PUBLISHED):
        raise Conflict(f"A {cls.status.value} class can't be published")
    upcoming = db.scalar(select(func.count()).select_from(ClassSession).where(
        ClassSession.class_id == cls.id, ClassSession.status == SessionStatus.SCHEDULED,
        ClassSession.starts_at > utcnow())) or 0
    if not upcoming:
        raise Unprocessable("Add at least one upcoming session time before publishing")
    if settings.meeting_link_required and not cls.meeting_url:
        raise Unprocessable("Add your Google Meet link (Edit class) before publishing")
    cls.status, cls.published_at = ClassStatus.PUBLISHED, cls.published_at or utcnow()
    db.flush()
    return cls


def unpublish_class(db: Session, cls: Class) -> Class:
    if cls.status != ClassStatus.PUBLISHED:
        raise Conflict("Only published classes can be unpublished")
    cls.status = ClassStatus.UNPUBLISHED
    db.commit()
    return cls


def add_schedule(db: Session, cls: Class, starts_at: dt.datetime) -> ClassSchedule:
    if cls.status in (ClassStatus.CANCELLED, ClassStatus.COMPLETED):
        raise Conflict("Sessions can't be added to this class")
    count = db.scalar(select(func.count()).select_from(ClassSchedule).where(ClassSchedule.class_id == cls.id)) or 0
    if count >= settings.MAX_CLASS_SESSIONS:
        raise Conflict(f"A class can have at most {settings.MAX_CLASS_SESSIONS} sessions")
    if db.scalar(select(ClassSchedule.id).where(ClassSchedule.class_id == cls.id, ClassSchedule.starts_at == starts_at)):
        raise Conflict("A session already exists at that time")
    sched = sess_svc.create_schedule_with_session(db, cls, starts_at)
    cls.sessions_count = max(cls.sessions_count, count + 1)
    db.commit()
    return sched


# ---- description media (images / PDFs) ----------------------------------------------------------
def media_to_dict(cls: Class, item: dict) -> dict:
    """Public shape of one attachment. The storage key is never exposed."""
    return {"id": item["id"], "name": item["name"], "content_type": item["content_type"], "size": item["size"],
            "is_image": item["content_type"].startswith("image/"),
            "url": f"/api/v1/classes/{cls.id}/media/{item['id']}"}


def find_media(cls: Class, media_id: str) -> dict | None:
    return next((m for m in (cls.media or []) if m["id"] == media_id), None)


def ensure_media_slot(cls: Class) -> None:
    """Cheap pre-check, done BEFORE the upload so no file is stored when the class is full."""
    if cls.status in (ClassStatus.CANCELLED, ClassStatus.COMPLETED):
        raise Conflict("Attachments can't be changed on this class")
    if len(cls.media or []) >= settings.MAX_CLASS_MEDIA:
        raise Conflict(f"A class can have at most {settings.MAX_CLASS_MEDIA} attachments")


def add_media(db: Session, cls: Class, stored: StoredFile) -> Class:
    # lock the row and re-read it, so two parallel uploads can't both slip past the limit
    locked = db.scalar(select(Class).where(Class.id == cls.id).with_for_update().execution_options(populate_existing=True))
    ensure_media_slot(locked)
    locked.media = [*(locked.media or []), {"id": uuid.uuid4().hex, "key": stored.key, "name": stored.filename,
                                            "content_type": stored.content_type, "size": stored.size}]
    db.commit()
    return locked


def remove_media(db: Session, cls: Class, media_id: str) -> Class:
    if cls.status in (ClassStatus.CANCELLED, ClassStatus.COMPLETED):
        raise Conflict("Attachments can't be changed on this class")
    item = find_media(cls, media_id)
    if item is None:
        raise NotFound("Attachment not found")
    cls.media = [m for m in cls.media if m["id"] != media_id]
    db.commit()
    storage.delete(item["key"])
    return cls


# ---- queries --------------------------------------------------------------------------------------
def _stats_subqueries():
    confirmed = (select(Enrollment.class_id, func.count().label("enrolled")).where(
        Enrollment.status == EnrollmentStatus.CONFIRMED).group_by(Enrollment.class_id).subquery())
    held = (select(Enrollment.class_id, func.count().label("held")).where(ACTIVE_HOLD).group_by(Enrollment.class_id).subquery())
    rating = (select(Review.class_id, func.round(func.avg(Review.rating), 1).label("rating"),
                     func.count().label("review_count")).group_by(Review.class_id).subquery())
    nxt = (select(ClassSession.class_id, func.min(ClassSession.starts_at).label("next_session_at")).where(
        ClassSession.status == SessionStatus.SCHEDULED, ClassSession.starts_at > func.now())
        .group_by(ClassSession.class_id).subquery())
    return confirmed, held, rating, nxt


def class_select() -> Select:
    confirmed, held, rating, nxt = _stats_subqueries()
    return (select(Class, User, UserProfile, Skill, SkillCategory,
                   func.coalesce(confirmed.c.enrolled, 0).label("enrolled"),
                   func.coalesce(held.c.held, 0).label("held"),
                   rating.c.rating, func.coalesce(rating.c.review_count, 0).label("review_count"),
                   nxt.c.next_session_at)
            .join(TeacherProfile, TeacherProfile.id == Class.teacher_id)
            .join(User, User.id == TeacherProfile.user_id)
            .join(UserProfile, UserProfile.user_id == User.id)
            .join(Skill, Skill.id == Class.skill_id)
            .join(SkillCategory, SkillCategory.id == Skill.category_id)
            .outerjoin(confirmed, confirmed.c.class_id == Class.id)
            .outerjoin(held, held.c.class_id == Class.id)
            .outerjoin(rating, rating.c.class_id == Class.id)
            .outerjoin(nxt, nxt.c.class_id == Class.id))


def row_to_dict(row, *, include_private: bool = False, schedules: list[dict] | None = None) -> dict:
    cls, teacher_user, tprofile, skill, cat, enrolled, held, rating, review_count, next_at = row
    seats_left = None if cls.capacity is None else max(cls.capacity - enrolled - held, 0)
    d = {
        "id": cls.id, "title": cls.title, "description": cls.description, "skill": skill.name,
        "skill_id": skill.id, "category": cat.name, "language": cls.language, "price": cls.price,
        "currency": settings.CURRENCY, "duration_minutes": cls.duration_minutes, "capacity": cls.capacity,
        "seats": cls.capacity, "sessions": cls.sessions_count, "sessions_count": cls.sessions_count,
        "schedule_text": cls.schedule_text, "when_text": cls.schedule_text or "", "status": cls.status.value,
        "teacher_id": cls.teacher_id, "teacher_user_id": teacher_user.id, "teacher": teacher_user.full_name,
        "college": tprofile.college, "enrolled": enrolled, "seats_left": seats_left,
        "is_full": cls.capacity is not None and seats_left == 0,
        "rating": float(rating) if rating is not None else None, "review_count": review_count,
        "next_session_at": next_at, "created_at": cls.created_at, "published_at": cls.published_at,
        "cancel_reason": cls.cancel_reason if include_private else None,
        "media": [media_to_dict(cls, m) for m in (cls.media or [])],
    }
    if include_private:
        d["meeting_url"] = cls.meeting_url
        d["calendar_url"] = cls.calendar_url
    if schedules is not None:
        d["schedules"] = schedules
    return d


def list_classes(db: Session, q: ClassQuery, page: int, page_size: int, offset: int) -> tuple[list[dict], int]:
    stmt = class_select().where(Class.status == ClassStatus.PUBLISHED, User.account_status == "active")
    if q.q:
        like = f"%{q.q.strip()}%"
        stmt = stmt.where(or_(Class.title.ilike(like), Class.description.ilike(like), Skill.name.ilike(like),
                              User.full_name.ilike(like)))
    if q.skill and q.skill.lower() != "all":
        stmt = stmt.where(func.lower(Skill.name) == q.skill.lower())
    if q.category:
        stmt = stmt.where(func.lower(SkillCategory.name) == q.category.lower())
    if q.language:
        stmt = stmt.where(func.lower(Class.language) == q.language.lower())
    if q.teacher:
        stmt = stmt.where(User.full_name.ilike(f"%{q.teacher.strip()}%"))
    if q.teacher_id:
        try:
            stmt = stmt.where(Class.teacher_id == uuid.UUID(q.teacher_id))
        except ValueError:
            raise Unprocessable("teacher_id must be a UUID")
    if q.min_price is not None:
        stmt = stmt.where(Class.price >= q.min_price)
    if q.max_price is not None:
        stmt = stmt.where(Class.price <= q.max_price)
    # classes with no upcoming sessions aren't bookable, hide them from discovery
    stmt = stmt.where(select(func.count()).select_from(ClassSession).where(
        ClassSession.class_id == Class.id, ClassSession.status == SessionStatus.SCHEDULED,
        ClassSession.starts_at > func.now()).scalar_subquery() > 0)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    order = {
        "newest": [Class.created_at.desc()], "price_asc": [Class.price.asc(), Class.created_at.desc()],
        "price_desc": [Class.price.desc(), Class.created_at.desc()],
        "rating": [func.coalesce(stmt.selected_columns.rating, 0).desc(), Class.created_at.desc()],
        "popular": [stmt.selected_columns.enrolled.desc(), Class.created_at.desc()],
        "soonest": [stmt.selected_columns.next_session_at.asc(), Class.created_at.desc()],
    }[q.sort]
    rows = db.execute(stmt.order_by(*order, Class.id).limit(page_size).offset(offset)).all()
    return [row_to_dict(r) for r in rows], total


def teacher_classes(db: Session, teacher: TeacherProfile) -> list[dict]:
    rows = db.execute(class_select().where(Class.teacher_id == teacher.id).order_by(Class.created_at.desc())).all()
    return [row_to_dict(r, include_private=True) for r in rows]


def get_class_row(db: Session, class_id: uuid.UUID):
    return db.execute(class_select().where(Class.id == class_id)).first()


def class_detail(db: Session, class_id: uuid.UUID, viewer: User | None) -> dict:
    row = get_class_row(db, class_id)
    if row is None:
        raise NotFound("Class not found")
    cls = row[0]
    is_owner = bool(viewer and viewer.teacher_profile and viewer.teacher_profile.id == cls.teacher_id)
    is_admin = bool(viewer and viewer.is_admin)
    enrolled = bool(viewer and db.scalar(select(Enrollment.id).where(
        Enrollment.class_id == cls.id, Enrollment.student_id == viewer.id,
        Enrollment.status == EnrollmentStatus.CONFIRMED)))
    if cls.status != ClassStatus.PUBLISHED and not (is_owner or is_admin or enrolled):
        raise NotFound("Class not found")
    private = is_owner or is_admin
    sess_rows = db.scalars(select(ClassSession).where(ClassSession.class_id == cls.id).order_by(ClassSession.starts_at)).all()
    schedules = [sess_svc.session_to_dict(s, include_link=(private or enrolled), cls=cls) for s in sess_rows]
    d = row_to_dict(row, include_private=private, schedules=schedules)
    d["viewer"] = {"is_owner": is_owner, "is_enrolled": enrolled}
    if enrolled and not private:
        d["meeting_url"] = cls.meeting_url
    return d
