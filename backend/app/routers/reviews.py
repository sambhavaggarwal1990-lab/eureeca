from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import Conflict, Forbidden, NotFound
from app.deps import current_user
from app.models import (Class, ClassSession, Enrollment, EnrollmentStatus, Review, SessionAttendance, SessionStatus,
                        TeacherProfile, User)
from app.schemas.common import Txt
from app.services.notifications import notify

router = APIRouter(prefix="/reviews", tags=["reviews"])


class ReviewIn(BaseModel):
    enrollment_id: uuid.UUID | None = None
    class_id: uuid.UUID | None = None
    rating: int = Field(ge=1, le=5)
    text: Txt(5, 2000) = Field(validation_alias="comment")

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _target(self):
        if not (self.enrollment_id or self.class_id):
            raise ValueError("Provide enrollment_id or class_id")
        return self


def eligibility(db: Session, enr: Enrollment) -> tuple[bool, str | None]:
    """Eligible = confirmed enrollment in a class that has at least one completed session
    (and, if REVIEW_REQUIRES_ATTENDANCE, the student joined one), not yet reviewed."""
    if enr.status != EnrollmentStatus.CONFIRMED:
        return False, "Only students with a confirmed enrolment can review"
    if db.scalar(select(Review.id).where(Review.enrollment_id == enr.id)):
        return False, "You have already reviewed this class"
    done = db.scalars(select(ClassSession.id).where(ClassSession.class_id == enr.class_id,
                                                    ClassSession.status == SessionStatus.COMPLETED)).all()
    if not done:
        return False, "You can review a class after at least one session has taken place"
    if settings.REVIEW_REQUIRES_ATTENDANCE and not db.scalar(
            select(SessionAttendance.id).where(SessionAttendance.enrollment_id == enr.id,
                                               SessionAttendance.session_id.in_(done))):
        return False, "Only students who attended a session can review"
    return True, None


@router.get("/eligible", summary="Enrolments I can review right now")
def eligible(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = []
    for enr in db.scalars(select(Enrollment).where(Enrollment.student_id == user.id,
                                                   Enrollment.status == EnrollmentStatus.CONFIRMED)):
        ok, _ = eligibility(db, enr)
        if ok:
            cls = db.get(Class, enr.class_id)
            out.append({"enrollment_id": enr.id, "class_id": cls.id, "class_title": cls.title})
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
def create_review(data: ReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Enrollment).where(Enrollment.student_id == user.id)
    stmt = stmt.where(Enrollment.id == data.enrollment_id) if data.enrollment_id else stmt.where(
        Enrollment.class_id == data.class_id, Enrollment.status == EnrollmentStatus.CONFIRMED)
    enr = db.scalar(stmt)
    if enr is None:
        raise NotFound("Enrolment not found")
    ok, why = eligibility(db, enr)
    if not ok:
        raise (Conflict if "already" in (why or "") else Forbidden)(why or "Not eligible")
    cls = db.get(Class, enr.class_id)
    review = Review(enrollment_id=enr.id, student_id=user.id, class_id=cls.id, teacher_id=cls.teacher_id,
                    rating=data.rating, text=data.text)
    db.add(review)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("You have already reviewed this class") from exc
    teacher_user = db.get(User, db.get(TeacherProfile, cls.teacher_id).user_id)
    notify(db, teacher_user, "new_review", "New review", f"{user.full_name.split()[0]} rated “{cls.title}” "
           f"{data.rating}/5.", "/dashboard", email=False)
    db.commit()
    return {"id": review.id, "class_id": cls.id, "rating": review.rating, "text": review.text,
            "created_at": review.created_at}
