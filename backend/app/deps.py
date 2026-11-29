"""FastAPI dependencies: authentication and role-based access control.
All authorization is enforced here / in services; the frontend is never trusted."""
from __future__ import annotations

import datetime as dt
import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import Forbidden, Unauthorized
from app.core.security import decode_access_token, utcnow
from app.models import AccountStatus, AuthSession, TeacherProfile, User
from app.services.users import can_book, is_approved_teacher

bearer = HTTPBearer(auto_error=False, description="JWT access token from /auth/login")


class Principal:
    """The authenticated user plus the server-side session behind the token."""

    def __init__(self, user: User, session: AuthSession):
        self.user, self.session = user, session


def _resolve(creds: HTTPAuthorizationCredentials | None, db: Session) -> Principal | None:
    if creds is None:
        return None
    payload = decode_access_token(creds.credentials)
    if payload is None:
        raise Unauthorized("Your session is invalid or has expired. Please sign in again.", code="token_invalid")
    try:
        sid, uid = uuid.UUID(payload["jti"]), uuid.UUID(payload["sub"])
    except ValueError as exc:
        raise Unauthorized("Invalid token", code="token_invalid") from exc
    sess = db.get(AuthSession, sid)
    now = utcnow()
    if sess is None or sess.user_id != uid or sess.revoked_at is not None or sess.expires_at <= now:
        raise Unauthorized("Your session has ended. Please sign in again.", code="session_ended")
    if now - sess.last_seen_at > dt.timedelta(minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES):
        sess.revoked_at = now
        db.commit()
        raise Unauthorized("You were signed out due to inactivity.", code="session_idle")
    user = db.get(User, uid)
    if user is None or user.account_status != AccountStatus.ACTIVE:
        raise Unauthorized("This account is not active.", code="account_inactive")
    if now - sess.last_seen_at > dt.timedelta(seconds=60):  # sliding window, throttled writes
        sess.last_seen_at = now
        db.commit()
    return Principal(user, sess)


def get_principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> Principal:
    p = _resolve(creds, db)
    if p is None:
        raise Unauthorized("Please sign in", code="not_authenticated")
    return p


def get_optional_principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                           db: Session = Depends(get_db)) -> Principal | None:
    return _resolve(creds, db)


def current_user(p: Principal = Depends(get_principal)) -> User:
    return p.user


def optional_user(p: Principal | None = Depends(get_optional_principal)) -> User | None:
    return p.user if p else None


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise Forbidden("Administrator access required", code="admin_only")
    return user


def require_verified_email(user: User = Depends(current_user)) -> User:
    if not user.email_verified:
        raise Forbidden("Please verify your email first", code="email_unverified")
    return user


def require_bookable(user: User = Depends(current_user)) -> User:
    """Student who has completed verification (college email OTP or approved document)."""
    if not can_book(user):
        if not user.email_verified:
            raise Forbidden("Please verify your email before booking classes", code="email_unverified")
        raise Forbidden("Your student verification is not complete yet", code="student_unverified")
    return user


def require_teacher(user: User = Depends(current_user)) -> TeacherProfile:
    """Only an *approved* teacher passes (FR-02, AC-07)."""
    if not is_approved_teacher(user):
        raise Forbidden("Only approved teachers can do this", code="teacher_not_approved")
    return user.teacher_profile
