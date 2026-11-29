from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import utcnow
from app.deps import current_user, require_teacher
from app.models import (Class, ClassSession, ClassStatus, Enrollment, EnrollmentStatus, LedgerEntryType, Notification,
                        Payment, PaymentStatus, Review, SessionAttendance, SessionStatus, TeacherPayout, TeacherProfile,
                        Transaction, User, PayoutStatus)
from app.routers.bookings import booking_to_dict
from app.routers.notifications import to_dict as notif_dict
from app.services import classes as class_svc
from app.services import payments as pay_svc
from app.services import sessions as sess_svc
from app.services.notifications import unread_count
from app.services.users import user_to_dict

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
ZERO = Decimal("0.00")


@router.get("/student", summary="Student dashboard (all figures computed from the database)")
def student(user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = utcnow()
    enrs = db.scalars(select(Enrollment).where(Enrollment.student_id == user.id)
                      .order_by(Enrollment.created_at.desc())).all()
    bookings = [booking_to_dict(db, e, with_checkout=True) for e in enrs]
    confirmed = [b for b in bookings if b["status"] == "confirmed"]
    upcoming = [b for b in confirmed if b["next_session_at"]]
    past = [b for b in confirmed if not b["next_session_at"]]
    sessions = db.execute(select(ClassSession, Class).join(Class, Class.id == ClassSession.class_id)
                          .join(Enrollment, Enrollment.class_id == Class.id)
                          .where(Enrollment.student_id == user.id, Enrollment.status == EnrollmentStatus.CONFIRMED,
                                 ClassSession.status == SessionStatus.SCHEDULED, ClassSession.ends_at > now)
                          .order_by(ClassSession.starts_at).limit(10)).all()
    attended = db.execute(select(func.count(), func.coalesce(func.sum(Class.duration_minutes), 0))
                          .select_from(SessionAttendance).join(Enrollment, Enrollment.id == SessionAttendance.enrollment_id)
                          .join(ClassSession, ClassSession.id == SessionAttendance.session_id)
                          .join(Class, Class.id == ClassSession.class_id)
                          .where(Enrollment.student_id == user.id)).one()
    spent = db.scalar(select(func.coalesce(func.sum(Payment.gross_amount), 0)).where(
        Payment.student_id == user.id, Payment.status == PaymentStatus.SUCCEEDED)) or ZERO
    payments = db.scalars(select(Payment).where(Payment.student_id == user.id).order_by(Payment.created_at.desc()).limit(10)).all()
    notifs = db.scalars(select(Notification).where(Notification.user_id == user.id)
                        .order_by(Notification.created_at.desc()).limit(5)).all()
    reviews = db.scalar(select(func.count()).select_from(Review).where(Review.student_id == user.id)) or 0
    return {
        "user": user_to_dict(user),
        "verification": {"status": user.verification_status.value, "method": user.verification_method.value
                         if user.verification_method else None, "email_verified": user.email_verified,
                         "reason": user.verification_reason},
        "stats": {"upcoming_classes": len(upcoming), "past_classes": len(past), "total_bookings": len(bookings),
                  "pending_payments": len([b for b in bookings if b["status"] == "pending_payment"]),
                  "total_spent": spent},
        "learning_activity": {"classes_joined": len(confirmed), "sessions_attended": attended[0],
                              "hours_learned": round((attended[1] or 0) / 60, 1), "reviews_written": reviews},
        "upcoming_classes": upcoming, "past_classes": past, "bookings": bookings[:50],
        "upcoming_sessions": [sess_svc.session_to_dict(s, include_link=True, cls=c, role="student") for s, c in sessions],
        "payments": [pay_svc.payment_to_dict(db, p) for p in payments],
        "notifications": [notif_dict(n) for n in notifs], "unread_notifications": unread_count(db, user.id),
    }


@router.get("/teacher", summary="Teacher dashboard (also works while an application is pending)")
def teacher(user: User = Depends(current_user), db: Session = Depends(get_db)):
    tp = user.teacher_profile
    base = {"user": user_to_dict(user), "application": None}
    if tp is None:
        return {**base, "application_status": "none", "is_teacher": False}
    from app.routers.teachers import application_to_dict
    base["application"] = application_to_dict(tp)
    if tp.status.value != "approved":
        return {**base, "application_status": tp.status.value, "is_teacher": False}
    now = utcnow()
    classes = class_svc.teacher_classes(db, tp)
    sessions = db.execute(select(ClassSession, Class).join(Class, Class.id == ClassSession.class_id)
                          .where(Class.teacher_id == tp.id, ClassSession.status == SessionStatus.SCHEDULED,
                                 ClassSession.ends_at > now).order_by(ClassSession.starts_at).limit(10)).all()
    students = db.scalar(select(func.count(func.distinct(Enrollment.student_id))).select_from(Enrollment)
                         .join(Class, Class.id == Enrollment.class_id)
                         .where(Class.teacher_id == tp.id, Enrollment.status == EnrollmentStatus.CONFIRMED)) or 0

    def ledger(entry: LedgerEntryType, *extra):
        return db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).join(Payment, Payment.id == Transaction.payment_id)
                         .where(Payment.teacher_id == tp.id, Transaction.entry_type == entry, *extra)) or ZERO

    earned = db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(
        Transaction.teacher_id == tp.id, Transaction.entry_type == LedgerEntryType.TEACHER_EARNING)) or ZERO
    paid_out = db.scalar(select(func.coalesce(func.sum(TeacherPayout.amount), 0)).where(
        TeacherPayout.teacher_id == tp.id, TeacherPayout.status == PayoutStatus.PAID)) or ZERO
    in_progress = db.scalar(select(func.coalesce(func.sum(TeacherPayout.amount), 0)).where(
        TeacherPayout.teacher_id == tp.id, TeacherPayout.status == PayoutStatus.PENDING)) or ZERO
    payouts = db.scalars(select(TeacherPayout).where(TeacherPayout.teacher_id == tp.id)
                         .order_by(TeacherPayout.created_at.desc()).limit(20)).all()
    delivered = db.execute(select(func.count(), func.coalesce(func.sum(Class.duration_minutes), 0))
                           .select_from(ClassSession).join(Class, Class.id == ClassSession.class_id)
                           .where(Class.teacher_id == tp.id, ClassSession.status == SessionStatus.COMPLETED)).one()
    avg, cnt = db.execute(select(func.round(func.avg(Review.rating), 1), func.count()).where(Review.teacher_id == tp.id)).one()
    gross = db.scalar(select(func.coalesce(func.sum(Payment.gross_amount), 0)).where(
        Payment.teacher_id == tp.id, Payment.status == PaymentStatus.SUCCEEDED)) or ZERO
    notifs = db.scalars(select(Notification).where(Notification.user_id == user.id)
                        .order_by(Notification.created_at.desc()).limit(5)).all()
    return {
        **base, "application_status": "approved", "is_teacher": True,
        "stats": {"classes_total": len(classes), "classes_published": len([c for c in classes if c["status"] == "published"]),
                  "students_enrolled": students, "upcoming_sessions": len(sessions)},
        "earnings": {"currency": "INR", "gross_sales": gross, "net_earned": earned, "paid_out": paid_out,
                     "payout_in_progress": in_progress, "balance_available": earned - paid_out - in_progress},
        "teaching_activity": {"sessions_taught": delivered[0], "hours_taught": round((delivered[1] or 0) / 60, 1),
                              "average_rating": float(avg) if avg is not None else None, "review_count": cnt},
        "classes": classes,
        "upcoming_sessions": [sess_svc.session_to_dict(s, include_link=True, cls=c, role="teacher") for s, c in sessions],
        "payouts": [{"id": p.id, "amount": p.amount, "status": p.status.value, "reference": p.reference,
                     "created_at": p.created_at, "paid_at": p.paid_at} for p in payouts],
        "notifications": [notif_dict(n) for n in notifs], "unread_notifications": unread_count(db, user.id),
    }
