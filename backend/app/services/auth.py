from __future__ import annotations

import datetime as dt
import logging
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import Conflict, Forbidden, TooManyRequests, Unauthorized, Unprocessable
from app.core.security import (burn_password_check, constant_time_equals, create_access_token, generate_otp,
                               hash_otp, hash_password, password_needs_rehash, utcnow, verify_password)
from app.integrations.email import EmailError, send_email
from app.models import (AccountStatus, AuthSession, EmailOTP, ReviewStatus, SkillKind, TeacherProfile, User,
                        UserProfile, VerificationMethod, VerificationStatus)
from app.schemas.auth import RegisterIn, TeacherApplicationIn
from app.services.notifications import notify
from app.services.users import set_user_skills

log = logging.getLogger("eurecaa.auth")


def is_college_email(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower()
    return bool(re.search(settings.COLLEGE_EMAIL_DOMAIN_REGEX, domain))


# ---- registration ---------------------------------------------------------------------
def register_user(db: Session, data: RegisterIn) -> tuple[User, str]:
    """Create the account (+ optional teacher application). Returns (user, otp)."""
    if db.scalar(select(User.id).where(User.email == data.email)):
        raise Conflict("An account with this email already exists. Try signing in.", code="email_taken")
    college_email = is_college_email(data.email)
    user = User(
        email=data.email, password_hash=hash_password(data.password), full_name=data.full_name, phone=data.phone,
        verification_method=VerificationMethod.COLLEGE_EMAIL if college_email else VerificationMethod.DOCUMENT,
        verification_status=VerificationStatus.UNVERIFIED)
    user.profile = UserProfile(college=data.college, course=data.course, academic_year=data.academic_year,
                               preferred_languages=data.preferred_languages)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # concurrent duplicate signup
        db.rollback()
        raise Conflict("An account with this email already exists. Try signing in.", code="email_taken") from exc
    set_user_skills(db, user, SkillKind.LEARN, data.skills_to_learn)
    set_user_skills(db, user, SkillKind.TEACH, data.skills_to_teach)
    if data.role in ("teacher", "both") and data.teacher_application:
        _create_application(db, user, data.teacher_application)
    notify(db, user, "registration", "Welcome to EURECAA",
           f"Hi {user.full_name.split()[0]}, your account has been created. "
           + ("Verify your college email with the OTP we sent to start booking classes."
              if college_email else
              "Verify your email with the OTP we sent, then upload your college fee slip or ID card for review."),
           "/dashboard", email=True)
    otp = issue_otp(db, user, enforce_cooldown=False)
    db.commit()
    return user, otp


def _create_application(db: Session, user: User, app_in: TeacherApplicationIn) -> TeacherProfile:
    tp = user.teacher_profile
    if tp and tp.status in (ReviewStatus.PENDING, ReviewStatus.APPROVED):
        raise Conflict(f"Your teacher application is already {tp.status.value}", code="application_exists")
    if tp is None:
        tp = TeacherProfile(user_id=user.id, institution=app_in.institution, designation=app_in.designation)
        user.teacher_profile = tp
    tp.institution, tp.designation = app_in.institution, app_in.designation
    tp.qualifications, tp.intended_skills = app_in.qualifications, list(app_in.intended_skills)
    tp.faculty_email = str(app_in.faculty_email).lower() if app_in.faculty_email else None
    tp.status, tp.rejection_reason, tp.reviewed_at, tp.reviewed_by_id = ReviewStatus.PENDING, None, None, None
    tp.applied_at = utcnow()
    db.flush()
    notify(db, user, "teacher_application_submitted", "Teacher application received",
           "Thanks for applying to teach on EURECAA. An administrator will review your application and "
           "you'll be notified of the decision.", "/dashboard")
    return tp


def submit_teacher_application(db: Session, user: User, app_in: TeacherApplicationIn) -> TeacherProfile:
    if not user.email_verified:
        raise Forbidden("Please verify your email before applying to teach", code="email_unverified")
    tp = _create_application(db, user, app_in)
    db.commit()
    return tp


# ---- OTP ----------------------------------------------------------------------------------
def issue_otp(db: Session, user: User, *, enforce_cooldown: bool = True) -> str:
    now = utcnow()
    last = db.scalar(select(EmailOTP).where(EmailOTP.user_id == user.id).order_by(EmailOTP.created_at.desc()).limit(1))
    if enforce_cooldown and last and (now - last.created_at).total_seconds() < settings.OTP_RESEND_COOLDOWN_SECONDS:
        wait = int(settings.OTP_RESEND_COOLDOWN_SECONDS - (now - last.created_at).total_seconds()) + 1
        raise TooManyRequests(f"Please wait {wait}s before requesting another code")
    for old in db.scalars(select(EmailOTP).where(EmailOTP.user_id == user.id, EmailOTP.consumed_at.is_(None))):
        old.consumed_at = now  # only the newest code is valid
    code = generate_otp()
    db.add(EmailOTP(user_id=user.id, code_hash=hash_otp(user.id, code),
                    expires_at=now + dt.timedelta(minutes=settings.OTP_TTL_MINUTES)))
    db.flush()
    return code


def send_otp_email(to: str, code: str) -> None:
    """Called from a FastAPI BackgroundTask (after the response)."""
    try:
        send_email(to, "Your EURECAA verification code",
                   f"Your EURECAA verification code is {code}. It expires in {settings.OTP_TTL_MINUTES} minutes.\n"
                   "If you didn't create an account, you can ignore this email.\n\n— Team EURECAA")
    except EmailError as exc:
        log.error("Could not send OTP email to %s: %s", to, exc)


def verify_email_otp(db: Session, user: User, code: str) -> User:
    if user.email_verified:
        return user
    now = utcnow()
    otp = db.scalar(select(EmailOTP).where(EmailOTP.user_id == user.id, EmailOTP.consumed_at.is_(None))
                    .order_by(EmailOTP.created_at.desc()).limit(1).with_for_update())
    if otp is None or otp.expires_at <= now:
        raise Unprocessable("This code has expired. Request a new one.", code="otp_expired")
    if otp.attempts >= settings.OTP_MAX_ATTEMPTS:
        otp.consumed_at = now
        db.commit()
        raise TooManyRequests("Too many incorrect attempts. Request a new code.")
    if not constant_time_equals(otp.code_hash, hash_otp(user.id, code)):
        otp.attempts += 1
        db.commit()
        raise Unprocessable("That code is incorrect.", code="otp_invalid")
    otp.consumed_at = now
    user.email_verified, user.email_verified_at = True, now
    if is_college_email(user.email):
        user.verification_method = VerificationMethod.COLLEGE_EMAIL
        user.verification_status, user.verification_reason = VerificationStatus.APPROVED, None
        notify(db, user, "verification_update", "College email verified",
               "Your college email is verified. You can now book classes.", "/classes")
    else:
        notify(db, user, "verification_update", "Email verified",
               "Your email is verified. Upload your college fee slip or ID card so we can verify you're a student.",
               "/dashboard")
    db.commit()
    return user


# ---- login / sessions ----------------------------------------------------------------------------
def authenticate(db: Session, email: str, password: str, ip: str | None, user_agent: str | None) -> tuple[User, str, dt.datetime]:
    now = utcnow()
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is None:
        burn_password_check(password)  # equalise timing
        raise Unauthorized("Invalid email or password", code="invalid_credentials")
    if user.locked_until and user.locked_until > now:
        mins = int((user.locked_until - now).total_seconds() // 60) + 1
        raise TooManyRequests(f"Too many failed sign-in attempts. Try again in {mins} minute(s).", code="account_locked")
    if not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.LOGIN_MAX_FAILURES:
            user.locked_until = now + dt.timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
            user.failed_login_count = 0
        db.commit()
        raise Unauthorized("Invalid email or password", code="invalid_credentials")
    if user.account_status != AccountStatus.ACTIVE:
        raise Forbidden("This account is not active. Contact support.", code="account_inactive")
    user.failed_login_count, user.locked_until, user.last_login_at = 0, None, now
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    token, exp = _new_session(db, user, ip, user_agent)
    db.commit()
    return user, token, exp


def _new_session(db: Session, user: User, ip: str | None, user_agent: str | None) -> tuple[str, dt.datetime]:
    sess = AuthSession(user_id=user.id, expires_at=utcnow() + dt.timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
                       ip_address=ip, user_agent=(user_agent or "")[:300])
    db.add(sess)
    db.flush()
    return create_access_token(user.id, sess.id)


def issue_session(db: Session, user: User, ip: str | None, user_agent: str | None) -> tuple[str, dt.datetime]:
    token, exp = _new_session(db, user, ip, user_agent)
    user.last_login_at = utcnow()
    db.commit()
    return token, exp


def revoke_session(db: Session, session: AuthSession) -> None:
    session.revoked_at = utcnow()
    db.commit()


def revoke_all_sessions(db: Session, user_id) -> None:
    now = utcnow()
    for s in db.scalars(select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))):
        s.revoked_at = now
