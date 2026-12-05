"""Session (live meeting) management: creation from schedules, access control,
cancellation, auto-completion and reminders."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Forbidden, NotFound
from app.core.security import utcnow
from app.integrations.video import get_video_provider
from app.models import (Class, ClassSchedule, ClassSession, ClassStatus, Enrollment, EnrollmentStatus,
                        SessionAttendance, SessionStatus, TeacherProfile, User)
from app.services.notifications import notify


def fmt_dt(value: dt.datetime) -> str:
    ist = value.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    return ist.strftime("%d %b %Y, %I:%M %p IST")


def create_schedule_with_session(db: Session, cls: Class, starts_at: dt.datetime) -> ClassSchedule:
    ends = starts_at + dt.timedelta(minutes=cls.duration_minutes)
    sched = ClassSchedule(class_id=cls.id, starts_at=starts_at, ends_at=ends)
    db.add(sched)
    db.flush()
    sess = ClassSession(class_id=cls.id, schedule_id=sched.id, starts_at=starts_at, ends_at=ends)
    assign_meeting(sess, cls)
    db.add(sess)
    db.flush()
    return sched


def assign_meeting(sess: ClassSession, cls: Class) -> None:
    if cls.meeting_url:  # teacher-supplied link
        sess.meeting_provider, sess.meeting_url, sess.meeting_ref = "manual", cls.meeting_url, None
    elif settings.meeting_link_required:
        # VIDEO_PROVIDER=manual: never invent a link. The session stays link-less until the teacher adds one.
        sess.meeting_provider, sess.meeting_url, sess.meeting_ref = None, None, None
    else:
        m = get_video_provider().create_meeting(title=cls.title, starts_at=sess.starts_at,
                                                duration_minutes=cls.duration_minutes)
        sess.meeting_provider, sess.meeting_url, sess.meeting_ref = m.provider, m.url, m.ref


def can_access_session(db: Session, user: User, sess: ClassSession) -> tuple[bool, Enrollment | None]:
    """Only the class's own teacher, an admin, or a *confirmed* student."""
    cls = sess.class_ if sess.class_ else db.get(Class, sess.class_id)
    if user.is_admin:
        return True, None
    if user.teacher_profile and cls.teacher_id == user.teacher_profile.id:
        return True, None
    enr = db.scalar(select(Enrollment).where(Enrollment.class_id == cls.id, Enrollment.student_id == user.id,
                                             Enrollment.status == EnrollmentStatus.CONFIRMED))
    return (enr is not None), enr


def session_to_dict(sess: ClassSession, *, include_link: bool, cls: Class | None = None, role: str | None = None) -> dict:
    cls = cls or sess.class_
    d = {"id": sess.id, "class_id": sess.class_id, "class_title": cls.title, "starts_at": sess.starts_at,
         "ends_at": sess.ends_at, "status": sess.status.value, "role": role,
         "meeting_provider": sess.meeting_provider if include_link else None,
         "is_placeholder_link": sess.meeting_provider == "mock" if include_link else None,
         "meeting_url": sess.meeting_url if include_link else None}
    return d


def get_session_for_user(db: Session, user: User, session_id: uuid.UUID) -> tuple[ClassSession, Enrollment | None]:
    sess = db.get(ClassSession, session_id)
    if sess is None:
        raise NotFound("Session not found")
    ok, enr = can_access_session(db, user, sess)
    if not ok:  # do not reveal that the session exists
        raise NotFound("Session not found")
    return sess, enr


def record_join(db: Session, sess: ClassSession, enr: Enrollment | None) -> None:
    if enr is None or sess.status == SessionStatus.CANCELLED:
        return
    if not db.scalar(select(SessionAttendance.id).where(SessionAttendance.session_id == sess.id,
                                                        SessionAttendance.enrollment_id == enr.id)):
        db.add(SessionAttendance(session_id=sess.id, enrollment_id=enr.id))
        db.commit()


def confirmed_students(db: Session, class_id) -> list[User]:
    return list(db.scalars(select(User).join(Enrollment, Enrollment.student_id == User.id)
                           .where(Enrollment.class_id == class_id, Enrollment.status == EnrollmentStatus.CONFIRMED)))


def cancel_session(db: Session, sess: ClassSession, reason: str) -> None:
    if sess.status != SessionStatus.SCHEDULED:
        raise Forbidden("Only scheduled sessions can be cancelled")
    sess.status, sess.cancel_reason = SessionStatus.CANCELLED, reason
    cls = db.get(Class, sess.class_id)
    for stu in confirmed_students(db, sess.class_id):
        notify(db, stu, "session_cancelled", "A class session was cancelled",
               f"The session of “{cls.title}” on {fmt_dt(sess.starts_at)} was cancelled. Reason: {reason}", "/dashboard",
               sms=True)


def reschedule_session(db: Session, sess: ClassSession, new_start: dt.datetime) -> None:
    cls = db.get(Class, sess.class_id)
    sched = db.get(ClassSchedule, sess.schedule_id)
    old = sess.starts_at
    sess.starts_at, sess.ends_at = new_start, new_start + dt.timedelta(minutes=cls.duration_minutes)
    sched.starts_at, sched.ends_at = sess.starts_at, sess.ends_at
    for stu in confirmed_students(db, sess.class_id):
        notify(db, stu, "session_rescheduled", "A class session was rescheduled",
               f"“{cls.title}” moved from {fmt_dt(old)} to {fmt_dt(sess.starts_at)}.", "/dashboard", sms=True)


# ---- periodic jobs ----------------------------------------------------------------------
def complete_finished_sessions(db: Session, now: dt.datetime | None = None) -> int:
    now = now or utcnow()
    n = 0
    for sess in db.scalars(select(ClassSession).where(ClassSession.status == SessionStatus.SCHEDULED,
                                                      ClassSession.ends_at <= now)):
        sess.status = SessionStatus.COMPLETED
        n += 1
    db.flush()
    # a published class whose sessions are all finished/cancelled becomes completed
    for cls in db.scalars(select(Class).where(Class.status == ClassStatus.PUBLISHED)):
        statuses = [s for (s,) in db.execute(select(ClassSession.status).where(ClassSession.class_id == cls.id))]
        if statuses and all(s != SessionStatus.SCHEDULED for s in statuses) and any(s == SessionStatus.COMPLETED for s in statuses):
            cls.status = ClassStatus.COMPLETED
    db.commit()
    return n


def send_reminders(db: Session, now: dt.datetime | None = None) -> int:
    """One reminder per (session, user): the tightest configured window the session has entered.
    `dedupe_key` makes this safe to run on multiple instances / repeatedly."""
    now = now or utcnow()
    windows = settings.reminder_hours
    if not windows:
        return 0
    horizon = now + dt.timedelta(hours=max(windows))
    sent = 0
    sessions = db.scalars(select(ClassSession).where(ClassSession.status == SessionStatus.SCHEDULED,
                                                     ClassSession.starts_at > now, ClassSession.starts_at <= horizon))
    for sess in sessions:
        hours_left = (sess.starts_at - now).total_seconds() / 3600
        window = min(h for h in windows if hours_left <= h)
        cls = db.get(Class, sess.class_id)
        teacher_user = db.get(User, db.get(TeacherProfile, cls.teacher_id).user_id)
        recipients = confirmed_students(db, cls.id) + [teacher_user]
        for u in recipients:
            n = notify(db, u, "class_reminder", f"Reminder: “{cls.title}” starts soon",
                       f"Your class starts at {fmt_dt(sess.starts_at)}. Open your dashboard to get the joining link.",
                       "/dashboard", sms=True, dedupe_key=f"reminder:{sess.id}:{u.id}:{window}h")
            sent += 1 if n else 0
    db.commit()
    return sent
