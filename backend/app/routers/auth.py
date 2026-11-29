from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.ratelimit import check_rate, client_ip, rate_limit
from app.deps import Principal, current_user, get_principal
from app.models import User
from app.schemas.auth import AuthOut, LoginIn, RegisterIn, UserOut, VerifyEmailIn
from app.schemas.common import Message
from app.services import auth as auth_svc
from app.services.users import user_to_dict

router = APIRouter(prefix="/auth", tags=["auth"])
_limit = Depends(rate_limit("auth", "AUTH_RATE_LIMIT_PER_MINUTE"))


def _verification_info(user: User, otp: str | None = None) -> dict:
    needs_document = not auth_svc.is_college_email(user.email)
    info = {
        "email_verified": user.email_verified,
        "method": user.verification_method.value if user.verification_method else None,
        "status": user.verification_status.value,
        "next_step": ("verify_email" if not user.email_verified else
                      "upload_document" if user.verification_status.value in ("unverified", "rejected") and needs_document
                      else "none"),
    }
    if otp and settings.DEV_EXPOSE_OTP and not settings.is_production:
        info["dev_otp"] = otp  # development convenience only; never enabled in production
    return info


def _auth_out(user: User, token: str, exp, otp: str | None = None) -> dict:
    return {"token": token, "token_type": "bearer", "expires_at": exp.isoformat(), "user": user_to_dict(user),
            "verification": _verification_info(user, otp)}


@router.post("/register", response_model=AuthOut, status_code=status.HTTP_201_CREATED, dependencies=[_limit])
def register(data: RegisterIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Student registration (optionally with a teacher application). Sends an email OTP."""
    user, otp = auth_svc.register_user(db, data)
    background.add_task(auth_svc.send_otp_email, user.email, otp)
    token, exp = auth_svc.issue_session(db, user, client_ip(request), request.headers.get("user-agent"))
    return _auth_out(user, token, exp, otp)


@router.post("/login", response_model=AuthOut, dependencies=[_limit])
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    check_rate(f"login-email:{data.email}", 10)  # also throttle per target account
    user, token, exp = auth_svc.authenticate(db, data.email, data.password, ip, request.headers.get("user-agent"))
    return _auth_out(user, token, exp)


@router.post("/logout", response_model=Message)
def logout(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    auth_svc.revoke_session(db, p.session)
    return {"message": "Signed out"}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user_to_dict(user)


@router.post("/verify-email", response_model=AuthOut, dependencies=[_limit])
def verify_email(data: VerifyEmailIn, request: Request, p: Principal = Depends(get_principal),
                 db: Session = Depends(get_db)):
    """Confirm the OTP that was emailed to the signed-in user."""
    user = auth_svc.verify_email_otp(db, p.user, data.otp)
    return {"token": "", "expires_at": p.session.expires_at.isoformat(), "user": user_to_dict(user),
            "verification": _verification_info(user)}


@router.post("/resend-otp", response_model=dict, dependencies=[_limit])
def resend_otp(background: BackgroundTasks, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    user = p.user
    if user.email_verified:
        return {"message": "Your email is already verified"}
    otp = auth_svc.issue_otp(db, user)
    db.commit()
    background.add_task(auth_svc.send_otp_email, user.email, otp)
    out = {"message": "A new code has been sent to your email"}
    if settings.DEV_EXPOSE_OTP and not settings.is_production:
        out["dev_otp"] = otp
    return out
