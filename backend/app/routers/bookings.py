from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.deps import current_user, require_bookable, require_teacher
from app.models import (Class, ClassSession, Enrollment, EnrollmentStatus, Payment, PaymentStatus, SessionStatus,
                        Skill, TeacherProfile, User, UserProfile)
from app.schemas.common import make_page, pagination
from app.services import bookings as svc
from app.services import payments as pay_svc

router = APIRouter(prefix="/bookings", tags=["bookings"])
enrollments_router = APIRouter(prefix="/enrollments", tags=["enrollments"])


class BookingIn(BaseModel):
    class_id: uuid.UUID


class BookingCancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


def booking_to_dict(db: Session, enr: Enrollment, *, with_checkout: bool = False) -> dict:
    cls = db.get(Class, enr.class_id)
    teacher = db.get(TeacherProfile, cls.teacher_id)
    skill = db.get(Skill, cls.skill_id)
    nxt = db.scalar(select(func.min(ClassSession.starts_at)).where(
        ClassSession.class_id == cls.id, ClassSession.status == SessionStatus.SCHEDULED,
        ClassSession.starts_at > func.now()))
    last = db.scalar(select(func.max(ClassSession.ends_at)).where(ClassSession.class_id == cls.id,
                                                                  ClassSession.status != SessionStatus.CANCELLED))
    d = {"id": enr.id, "class_id": cls.id, "title": cls.title, "skill": skill.name, "language": cls.language,
         "price": cls.price, "teacher": teacher.user.full_name, "status": enr.status.value,
         "hold_expires_at": enr.hold_expires_at, "confirmed_at": enr.confirmed_at, "cancelled_at": enr.cancelled_at,
         "cancel_reason": enr.cancel_reason, "created_at": enr.created_at, "next_session_at": nxt,
         "last_session_ends_at": last, "class_status": cls.status.value, "when_text": cls.schedule_text or "",
         "payment_status": None}
    latest = enr.payments[-1] if enr.payments else None
    if latest:
        d["payment_status"] = latest.status.value
        d["payment_id"] = latest.id
        if with_checkout and latest.status in (PaymentStatus.CREATED, PaymentStatus.PENDING):
            d["checkout"] = pay_svc.checkout_data(latest)
    return d


@router.post("", status_code=status.HTTP_201_CREATED,
             summary="Book a class: reserves a seat and creates the payment order")
def create_booking(data: BookingIn, student: User = Depends(require_bookable), db: Session = Depends(get_db)):
    enr = svc.create_booking(db, student, data.class_id)
    pay_svc.create_attempt(db, enr)
    db.refresh(enr)
    return booking_to_dict(db, enr, with_checkout=True)


@router.get("", summary="My bookings (history)")
def my_bookings(status_: Literal["pending_payment", "confirmed", "cancelled", "expired"] | None = Query(None, alias="status"),
                page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size)
    stmt = select(Enrollment).where(Enrollment.student_id == user.id)
    if status_:
        stmt = stmt.where(Enrollment.status == EnrollmentStatus(status_))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Enrollment.created_at.desc()).limit(page_size).offset(offset)).all()
    return make_page([booking_to_dict(db, e, with_checkout=True) for e in rows], total, page, page_size)


@router.get("/{booking_id}")
def get_booking(booking_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    enr = svc.get_owned_enrollment(db, user, booking_id)
    return booking_to_dict(db, enr, with_checkout=True)


@router.post("/{booking_id}/cancel", summary="Cancel a booking (refund queued if already paid)")
def cancel(booking_id: uuid.UUID, data: BookingCancelIn | None = None, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    enr = svc.cancel_booking(db, user, booking_id, data.reason if data else None)
    return booking_to_dict(db, enr)


@enrollments_router.get("/teaching", summary="Students enrolled across the teacher's classes")
def teaching_enrollments(class_id: uuid.UUID | None = None, page: int = Query(1, ge=1),
                         page_size: int = Query(20, ge=1, le=100), teacher: TeacherProfile = Depends(require_teacher),
                         db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size)
    stmt = (select(Enrollment, Class, User, UserProfile).join(Class, Class.id == Enrollment.class_id)
            .join(User, User.id == Enrollment.student_id).join(UserProfile, UserProfile.user_id == User.id)
            .where(Class.teacher_id == teacher.id, Enrollment.status == EnrollmentStatus.CONFIRMED))
    if class_id:
        stmt = stmt.where(Class.id == class_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Enrollment.confirmed_at.desc()).limit(page_size).offset(offset)).all()
    return make_page([{"enrollment_id": e.id, "class_id": c.id, "class_title": c.title, "student_id": u.id,
                       "student_name": u.full_name, "college": p.college, "course": p.course,
                       "enrolled_at": e.confirmed_at} for e, c, u, p in rows], total, page, page_size)
