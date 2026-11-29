from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import Conflict, Forbidden
from app.deps import current_user
from app.models import (Class, ClassSession, Enrollment, EnrollmentStatus, SessionStatus, TeacherProfile, User)
from app.schemas.classes import CancelIn, SessionUpdate
from app.services import sessions as svc
from app.services.users import is_approved_teacher

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.get("/upcoming", summary="My upcoming sessions (as student and as teacher)")
def upcoming(limit: int = Query(20, ge=1, le=100), user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.core.security import utcnow
    now = utcnow()
    out = []
    student_rows = db.execute(
        select(ClassSession, Class).join(Class, Class.id == ClassSession.class_id)
        .join(Enrollment, Enrollment.class_id == Class.id)
        .where(Enrollment.student_id == user.id, Enrollment.status == EnrollmentStatus.CONFIRMED,
               ClassSession.status == SessionStatus.SCHEDULED, ClassSession.ends_at > now)
        .order_by(ClassSession.starts_at).limit(limit)).all()
    out += [svc.session_to_dict(s, include_link=True, cls=c, role="student") for s, c in student_rows]
    if is_approved_teacher(user):
        teach_rows = db.execute(
            select(ClassSession, Class).join(Class, Class.id == ClassSession.class_id)
            .where(Class.teacher_id == user.teacher_profile.id, ClassSession.status == SessionStatus.SCHEDULED,
                   ClassSession.ends_at > now).order_by(ClassSession.starts_at).limit(limit)).all()
        out += [svc.session_to_dict(s, include_link=True, cls=c, role="teacher") for s, c in teach_rows]
    out.sort(key=lambda d: d["starts_at"])
    return out[:limit]


@router.get("/{session_id}", summary="Session details (404 unless you teach it or are enrolled)")
def get_session(session_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess, enr = svc.get_session_for_user(db, user, session_id)
    return svc.session_to_dict(sess, include_link=True, cls=sess.class_)


@router.post("/{session_id}/join", summary="Get the meeting link (records attendance for students)")
def join(session_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess, enr = svc.get_session_for_user(db, user, session_id)
    if sess.status == SessionStatus.CANCELLED:
        raise Conflict("This session was cancelled", code="session_cancelled")
    svc.record_join(db, sess, enr)
    return svc.session_to_dict(sess, include_link=True, cls=sess.class_)


def _teacher_session(db: Session, user: User, session_id: uuid.UUID) -> ClassSession:
    sess = db.get(ClassSession, session_id)
    cls = db.get(Class, sess.class_id) if sess else None
    if not sess or not user.teacher_profile or cls.teacher_id != user.teacher_profile.id:
        if sess and not user.is_admin:
            pass
        raise Forbidden("Only the class teacher can change a session")
    return sess


@router.patch("/{session_id}", summary="Teacher: reschedule or change the meeting link of a scheduled session")
def update(session_id: uuid.UUID, data: SessionUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = _teacher_session(db, user, session_id)
    if sess.status != SessionStatus.SCHEDULED:
        raise Conflict("Only scheduled sessions can be changed")
    if data.starts_at:
        svc.reschedule_session(db, sess, data.starts_at)
    if data.meeting_url:
        sess.meeting_provider, sess.meeting_url = "manual", data.meeting_url
    db.commit()
    return svc.session_to_dict(sess, include_link=True, cls=sess.class_)


@router.post("/{session_id}/cancel", summary="Teacher: cancel one session (students are notified)")
def cancel(session_id: uuid.UUID, data: CancelIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = _teacher_session(db, user, session_id)
    svc.cancel_session(db, sess, data.reason)
    db.commit()
    return svc.session_to_dict(sess, include_link=True, cls=sess.class_)
