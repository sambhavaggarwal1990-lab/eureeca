"""Extended EURECAA workflows: verification, private files, sessions, payment gateway,
ledger, payouts, categories, contact/support, and administrative operations.

Imported by app.main after its compatibility API is defined.
"""
from __future__ import annotations
import hashlib, hmac, json, os, re, secrets, smtplib, uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, mapped_column, Session

from app.main import (app, Base, User, Class, Enrollment, Payment, Notification, AdminLog,
                      Review, get_db, current_user, admin_user, now, commission_breakdown,
                      user_out, class_out, SessionLocal)

router = APIRouter(prefix="/api/v1")

class UserProfile(Base):
    __tablename__ = "user_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    designation: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    bio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    photo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    preferred_languages: Mapped[str] = mapped_column(Text, default="[]")
    skills_to_learn: Mapped[str] = mapped_column(Text, default="[]")
    skills_to_teach: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class TeacherProfile(Base):
    __tablename__ = "teacher_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    institution: Mapped[str] = mapped_column(String(180))
    designation: Mapped[str] = mapped_column(String(120))
    qualifications: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    skills: Mapped[str] = mapped_column(Text, default="[]")
    languages: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

class EmailOTP(Base):
    __tablename__ = "email_otps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(30), default="verify_email")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class RevokedToken(Base):
    __tablename__ = "revoked_tokens"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

class SkillCategory(Base):
    __tablename__ = "skill_categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Skill(Base):
    __tablename__ = "skills"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("skill_categories.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class UserSkill(Base):
    __tablename__ = "user_skills"
    __table_args__ = (UniqueConstraint("user_id", "skill_id", "skill_type", name="uq_user_skill_type"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    skill_type: Mapped[str] = mapped_column(String(10))  # learn | teach
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ClassSession(Base):
    __tablename__ = "class_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    meeting_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="scheduled", index=True)
    reminder_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    event_id: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    payment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("payments.id"), nullable=True)
    payload: Mapped[str] = mapped_column(Text, default="{}")
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class TeacherPayout(Base):
    __tablename__ = "teacher_payouts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10,2))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    provider_reference: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ContactSubmission(Base):
    __tablename__ = "contact_submissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    subject: Mapped[str] = mapped_column(String(180), default="Contact")
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class SupportIssue(Base):
    __tablename__ = "support_issues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    subject: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    admin_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class InterestSubmission(Base):
    __tablename__ = "interest_submissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), index=True)
    college: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    skills: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class CommissionRule(Base):
    __tablename__ = "commission_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    threshold: Mapped[Decimal] = mapped_column(Numeric(10,2), default=Decimal("1000.00"))
    rate_up_to: Mapped[Decimal] = mapped_column(Numeric(5,4), default=Decimal("0.23"))
    rate_above: Mapped[Decimal] = mapped_column(Numeric(5,4), default=Decimal("0.27"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5,4), default=Decimal("0.03"))
    tax_base: Mapped[str] = mapped_column(String(20), default="gross")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class SessionAttendance(Base):
    __tablename__ = "session_attendance"
    __table_args__ = (UniqueConstraint("session_id", "student_id", name="uq_session_attendance"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("class_sessions.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    attended: Mapped[bool] = mapped_column(Boolean, default=False)
    marked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class TransactionLedger(Base):
    __tablename__ = "transaction_ledger"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    entry_type: Mapped[str] = mapped_column(String(30))
    amount: Mapped[Decimal] = mapped_column(Numeric(10,2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    reference: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class VerifyOTPIn(BaseModel): email: EmailStr; code: str = Field(min_length=6, max_length=6)
class SendOTPIn(BaseModel): email: EmailStr
class ProfileUpdateIn(BaseModel):
    designation: Optional[str] = Field(default=None,max_length=120)
    bio: Optional[str] = Field(default=None,max_length=3000)
    preferred_languages: list[str] = Field(default_factory=list,max_length=10)
    skills_to_learn: list[str] = Field(default_factory=list,max_length=3)
    skills_to_teach: list[str] = Field(default_factory=list,max_length=3)

class TeacherApplicationIn(BaseModel):
    institution: str = Field(min_length=2, max_length=180)
    designation: str = Field(min_length=2, max_length=120)
    qualifications: str = Field(default="", max_length=5000)
    skills: list[str] = Field(min_length=1, max_length=3)
    languages: list[str] = Field(default_factory=list, max_length=10)
class SessionIn(BaseModel):
    starts_at: datetime; ends_at: datetime; meeting_url: Optional[str] = None
class PaymentOrderIn(BaseModel): enrollment_id: int
class ManualPaymentIn(BaseModel): payment_id: int; utr: str = Field(pattern=r"^[0-9]{12}$")
class MockPaymentIn(BaseModel): payment_id: int; outcome: str = Field(pattern="^(success|failed|pending)$")
class RazorpayVerifyIn(BaseModel): payment_id:int; razorpay_order_id:str; razorpay_payment_id:str; razorpay_signature:str
class PayoutDecisionIn(BaseModel): status: str = Field(pattern="^(paid|failed|pending)$"); provider_reference: Optional[str] = None
class ContactIn(BaseModel): name: str = Field(min_length=2,max_length=120); email: EmailStr; phone: Optional[str]=None; subject: str=Field(default="Contact",max_length=180); message: str=Field(min_length=5,max_length=5000)
class SupportIssueIn(BaseModel): subject:str=Field(min_length=3,max_length=180); description:str=Field(min_length=5,max_length=5000)
class InterestIn(BaseModel): name: str=Field(min_length=2,max_length=120); email: EmailStr; college: Optional[str]=None; skills: list[str]=Field(default_factory=list)
class ReviewInV1(BaseModel): enrollment_id: int; rating: int=Field(ge=1,le=5); comment: str=Field(min_length=5,max_length=3000)
class ClassUpdateIn(BaseModel):
    title: Optional[str]=Field(default=None,min_length=6,max_length=180)
    description: Optional[str]=Field(default=None,min_length=20,max_length=10000)
    skill: Optional[str]=None; price: Optional[int]=Field(default=None,ge=29,le=100000)
    seats: Optional[int]=Field(default=None,ge=1,le=500); sessions: Optional[int]=Field(default=None,ge=1,le=100)
    when_text: Optional[str]=None; language: Optional[str]=None; meet: Optional[str]=None; status: Optional[str]=Field(default=None,pattern="^(draft|published|unpublished|cancelled)$")

UPLOAD_DIR = Path(os.getenv("PRIVATE_UPLOAD_DIR", "./private_uploads")).resolve()
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", "5242880"))
ALLOWED_DOC_TYPES = {"application/pdf", "image/jpeg", "image/png"}

class LocalRateLimitMiddleware:
    """Small single-process guard for local/dev; production should also use edge/WAF limits."""
    def __init__(self, app): self.app=app; self.hits={}
    async def __call__(self, scope, receive, send):
        if scope["type"]=="http" and scope.get("path") in {"/api/signup","/api/login","/api/v1/auth/send-otp"}:
            client=scope.get("client"); ip=client[0] if client else "unknown"
            key=(ip,scope.get("path")); current=__import__("time").time(); bucket=[t for t in self.hits.get(key,[]) if current-t<60]
            if len(bucket)>=10:
                body=b'{"detail":"Too many requests. Try again in one minute."}'
                await send({"type":"http.response.start","status":429,"headers":[(b"content-type",b"application/json"),(b"retry-after",b"60")]})
                await send({"type":"http.response.body","body":body}); return
            bucket.append(current); self.hits[key]=bucket
        await self.app(scope,receive,send)

app.add_middleware(LocalRateLimitMiddleware)


def create_and_send_otp(email: str, db: Session):
    code=f"{secrets.randbelow(1000000):06d}"; salt=os.getenv("OTP_SECRET",os.getenv("SECRET_KEY","local-otp-secret"))
    digest=hashlib.sha256(f"{salt}:{email}:{code}".encode()).hexdigest()
    db.add(EmailOTP(email=email,code_hash=digest,purpose="verify_email",expires_at=now()+timedelta(minutes=10))); db.commit()
    delivered=send_email(email,"Verify your EURECAA account",f"Your EURECAA verification code is {code}. It expires in 10 minutes.")
    return {"sent":delivered,"development_otp":code if not delivered and os.getenv("APP_ENV","development")!="production" else None}

def send_email(to: str, subject: str, body: str):
    host=os.getenv("SMTP_HOST"); user=os.getenv("SMTP_USER"); password=os.getenv("SMTP_PASSWORD")
    if not host or not user or not password:
        if os.getenv("APP_ENV", "development") == "production":
            raise RuntimeError("Email provider is not configured")
        return False
    msg=EmailMessage(); msg["Subject"]=subject; msg["From"]=os.getenv("SMTP_FROM",user); msg["To"]=to; msg.set_content(body)
    with smtplib.SMTP(host,int(os.getenv("SMTP_PORT","587")),timeout=15) as smtp:
        smtp.starttls(); smtp.login(user,password); smtp.send_message(msg)
    return True

def notify(db: Session, user_id: int, title: str, message: str, email: Optional[str]=None):
    db.add(Notification(user_id=user_id,title=title,message=message))
    if email:
        try: send_email(email,title,message)
        except Exception: pass

def admin_log(db: Session, admin: User, action: str, target_type: str, target_id: str):
    db.add(AdminLog(admin_id=admin.id,action=action,target_type=target_type,target_id=target_id))

def current_user_unverified(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    """Allows pending users to access only the document-upload route after signup."""
    import jwt
    from app.main import SECRET_KEY
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"Please sign in")
    try:
        payload=jwt.decode(authorization[7:],SECRET_KEY,algorithms=["HS256"])
        if payload.get("jti") and db.get(RevokedToken,payload["jti"]): raise HTTPException(401,"Session has been revoked")
        user=db.get(User,int(payload["sub"]))
    except HTTPException: raise
    except Exception: raise HTTPException(401,"Session expired. Please sign in again.")
    if not user or not user.is_active: raise HTTPException(401,"Account unavailable")
    return user

def doc_storage_key(user_id:int, filename:str):
    suffix=Path(filename).suffix.lower()
    return f"{user_id}/{uuid.uuid4().hex}{suffix}"

@router.post("/auth/send-otp")
def send_otp(data: SendOTPIn, db: Session=Depends(get_db)):
    email=str(data.email).lower(); user=db.scalar(select(User).where(User.email==email))
    if not user: raise HTTPException(404,"Account not found. Register first.")
    recent=db.scalar(select(func.count(EmailOTP.id)).where(EmailOTP.email==email,EmailOTP.created_at>now()-timedelta(minutes=15))) or 0
    if recent>=5: raise HTTPException(429,"Too many OTP requests. Try again later.")
    code=f"{secrets.randbelow(1000000):06d}"; salt=os.getenv("OTP_SECRET",os.getenv("SECRET_KEY","local-otp-secret"))
    digest=hashlib.sha256(f"{salt}:{email}:{code}".encode()).hexdigest()
    db.add(EmailOTP(email=email,code_hash=digest,purpose="verify_email",expires_at=now()+timedelta(minutes=10)))
    db.commit()
    delivered=send_email(email,"Verify your EURECAA account",f"Your EURECAA verification code is {code}. It expires in 10 minutes.")
    response={"ok":True,"message":"OTP sent" if delivered else "Development OTP generated; configure SMTP for delivery."}
    if os.getenv("APP_ENV","development")!="production" and not delivered: response["development_otp"]=code
    return response

@router.post("/auth/verify-otp")
def verify_otp(data: VerifyOTPIn, db: Session=Depends(get_db)):
    email=str(data.email).lower(); row=db.scalar(select(EmailOTP).where(EmailOTP.email==email,EmailOTP.purpose=="verify_email",EmailOTP.consumed.is_(False)).order_by(EmailOTP.created_at.desc()))
    if not row or (row.expires_at.replace(tzinfo=timezone.utc) if row.expires_at.tzinfo is None else row.expires_at)<now() or row.attempts>=5: raise HTTPException(400,"OTP expired or invalid")
    row.attempts+=1; salt=os.getenv("OTP_SECRET",os.getenv("SECRET_KEY","local-otp-secret")); digest=hashlib.sha256(f"{salt}:{email}:{data.code}".encode()).hexdigest()
    if not hmac.compare_digest(row.code_hash,digest): db.commit(); raise HTTPException(400,"OTP expired or invalid")
    row.consumed=True; user=db.scalar(select(User).where(User.email==email))
    if not user: raise HTTPException(404,"Account not found")
    user.verification_status="approved"; user.verification_method="college_email"
    db.add(Notification(user_id=user.id,title="Email verified",message="Your college email has been verified.")); db.commit()
    return {"ok":True,"verification_status":"approved"}

@router.post("/teachers/apply",status_code=201)
def apply_teacher(data:TeacherApplicationIn,u:User=Depends(current_user_unverified),db:Session=Depends(get_db)):
    existing=db.scalar(select(TeacherProfile).where(TeacherProfile.user_id==u.id))
    if existing and existing.status=="pending": raise HTTPException(409,"A teacher application is already pending")
    if existing: db.delete(existing); db.flush()
    profile=TeacherProfile(user_id=u.id,institution=data.institution,designation=data.designation,qualifications=data.qualifications,skills=json.dumps(data.skills),languages=json.dumps(data.languages),status="pending")
    u.teach_status="pending"; db.add(profile); notify(db,u.id,"Teacher application submitted","Your application is awaiting administrator review.",u.email); db.commit()
    return {"ok":True,"status":"pending"}

@router.get("/teachers/{user_id}")
def teacher_public_profile(user_id:int,db:Session=Depends(get_db)):
    u=db.get(User,user_id); p=db.scalar(select(TeacherProfile).where(TeacherProfile.user_id==user_id,TeacherProfile.status=="approved"))
    if not u or not p: raise HTTPException(404,"Verified teacher not found")
    return {"id":u.id,"name":u.name,"college":u.college,"designation":p.designation,"institution":p.institution,"skills":json.loads(p.skills),"languages":json.loads(p.languages)}

@router.post("/verification/documents",status_code=201)
async def upload_verification_document(document_type:str=Query(pattern="^(fee_slip|id_card)$"),file:UploadFile=File(...),u:User=Depends(current_user_unverified),db:Session=Depends(get_db)):
    if file.content_type not in ALLOWED_DOC_TYPES: raise HTTPException(415,"Only PDF, JPG and PNG files are accepted")
    content=await file.read(MAX_UPLOAD_BYTES+1)
    if len(content)>MAX_UPLOAD_BYTES: raise HTTPException(413,"Document exceeds the 5 MB limit")
    if file.content_type=="application/pdf" and not content.startswith(b"%PDF"): raise HTTPException(415,"Invalid PDF file")
    if file.content_type=="image/png" and not content.startswith(b"\x89PNG\r\n\x1a\n"): raise HTTPException(415,"Invalid PNG file")
    if file.content_type=="image/jpeg" and not content.startswith(b"\xff\xd8\xff"): raise HTTPException(415,"Invalid JPEG file")
    from app.main import VerificationDocument
    key=doc_storage_key(u.id,file.filename or "document.pdf"); path=UPLOAD_DIR/key; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(content)
    row=VerificationDocument(user_id=u.id,document_name=f"{document_type}:{Path(file.filename or 'document').name}",storage_key=key,status="pending")
    u.verification_method="manual_document"; u.verification_status="pending"; db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"status":row.status,"message":"Document submitted for private administrator review."}

@router.get("/admin/verification/documents")
def admin_documents(status:str=Query(default="pending",pattern="^(pending|approved|rejected|all)$"),u:User=Depends(admin_user),db:Session=Depends(get_db)):
    from app.main import VerificationDocument
    stmt=select(VerificationDocument).order_by(VerificationDocument.id.desc())
    if status!="all": stmt=stmt.where(VerificationDocument.status==status)
    items=[]
    for x in db.scalars(stmt.limit(200)).all():
        owner=db.get(User,x.user_id)
        items.append({"id":x.id,"user_id":x.user_id,"student":owner.name if owner else None,"email":owner.email if owner else None,"document_name":x.document_name,"status":x.status,"available":(UPLOAD_DIR/x.storage_key).is_file()})
    return {"items":items}

@router.get("/admin/verification/documents/{document_id}/download")
def admin_download_document(document_id:int,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    from fastapi.responses import FileResponse
    from app.main import VerificationDocument
    row=db.get(VerificationDocument,document_id)
    if not row: raise HTTPException(404,"Document not found")
    path=(UPLOAD_DIR/row.storage_key).resolve()
    if UPLOAD_DIR not in path.parents or not path.is_file(): raise HTTPException(404,"Document file unavailable")
    return FileResponse(path,filename=Path(row.document_name.split(":",1)[-1]).name,media_type={".pdf":"application/pdf",".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg"}.get(path.suffix.lower(),"application/octet-stream"),headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})

@router.post("/admin/verification/documents/{document_id}/decision")
def decide_document(document_id:int,decision:str=Query(pattern="^(approved|rejected)$"),reason:Optional[str]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    from app.main import VerificationDocument
    row=db.get(VerificationDocument,document_id)
    if not row or row.status!="pending": raise HTTPException(404,"Pending document not found")
    row.status=decision; row.reviewed_by=u.id; row.reviewed_at=now(); user=db.get(User,row.user_id)
    user.verification_status=decision
    notify(db,user.id,"Student verification update",f"Your document verification was {decision}."+(f" Reason: {reason}" if reason else ""),user.email)
    admin_log(db,u,f"document_{decision}","verification_document",str(row.id)); db.commit()
    if decision=="approved" and os.getenv("DELETE_VERIFIED_DOCUMENTS","false").lower()=="true":
        p=UPLOAD_DIR/row.storage_key
        if p.exists(): p.unlink()
    return {"ok":True,"status":decision}

@router.get("/classes")
def discover_classes(q:Optional[str]=None,skill:Optional[str]=None,language:Optional[str]=None,page:int=Query(default=1,ge=1),per_page:int=Query(default=20,ge=1,le=100),db:Session=Depends(get_db)):
    from sqlalchemy import or_
    stmt=select(Class).join(User,Class.teacher_id==User.id).where(Class.status=="published")
    if q: stmt=stmt.where(or_(Class.title.ilike(f"%{q}%"),Class.skill.ilike(f"%{q}%"),User.name.ilike(f"%{q}%")))
    if skill: stmt=stmt.where(Class.skill.ilike(f"%{skill}%"))
    if language: stmt=stmt.where(Class.language.ilike(f"%{language}%"))
    total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows=db.scalars(stmt.order_by(Class.created_at.desc()).offset((page-1)*per_page).limit(per_page)).all()
    return {"items":[class_out(db,x) for x in rows],"pagination":{"page":page,"per_page":per_page,"total":total,"pages":(total+per_page-1)//per_page}}

@router.get("/profiles/me")
def get_my_profile(u:User=Depends(current_user),db:Session=Depends(get_db)):
    p=db.scalar(select(UserProfile).where(UserProfile.user_id==u.id))
    return {"user":user_out(u),"profile":{"designation":p.designation if p else None,"bio":p.bio if p else None,"photo_url":p.photo_url if p else None,"preferred_languages":json.loads(p.preferred_languages) if p else [],"skills_to_learn":json.loads(p.skills_to_learn) if p else [],"skills_to_teach":json.loads(p.skills_to_teach) if p else []}}

@router.patch("/profiles/me")
def update_my_profile(data:ProfileUpdateIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    p=db.scalar(select(UserProfile).where(UserProfile.user_id==u.id))
    if not p: p=UserProfile(user_id=u.id); db.add(p)
    for key,value in data.model_dump(exclude_unset=True).items():
        if key in ("preferred_languages","skills_to_learn","skills_to_teach"): setattr(p,key,json.dumps(value))
        else: setattr(p,key,value)
    db.commit(); return {"ok":True,"profile":{"designation":p.designation,"bio":p.bio,"preferred_languages":json.loads(p.preferred_languages),"skills_to_learn":json.loads(p.skills_to_learn),"skills_to_teach":json.loads(p.skills_to_teach)}}

@router.get("/classes/{class_id}")
def class_detail(class_id:int,db:Session=Depends(get_db)):
    cl=db.get(Class,class_id)
    if not cl or cl.status!="published": raise HTTPException(404,"Class not found")
    return {"class":class_out(db,cl),"schedules":[{"id":s.id,"starts_at":s.starts_at.isoformat(),"ends_at":s.ends_at.isoformat()} for s in db.scalars(select(ClassSession).where(ClassSession.class_id==cl.id,ClassSession.status=="scheduled").order_by(ClassSession.starts_at)).all()]}

@router.get("/classes/{class_id}/students")
def class_students(class_id:int,u:User=Depends(current_user),db:Session=Depends(get_db)):
    cl=db.get(Class,class_id)
    if not cl or (cl.teacher_id!=u.id and u.role!="admin"): raise HTTPException(404,"Class not found")
    rows=db.execute(select(Enrollment,User).join(User,Enrollment.user_id==User.id).where(Enrollment.class_id==class_id,Enrollment.status=="confirmed")).all()
    return {"items":[{"enrollment_id":e.id,"student_id":s.id,"name":s.name,"email":s.email,"college":s.college} for e,s in rows]}

@router.patch("/classes/{class_id}")
def update_class(class_id:int,data:ClassUpdateIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    cl=db.get(Class,class_id)
    if not cl or (cl.teacher_id!=u.id and u.role!="admin"): raise HTTPException(404,"Class not found")
    if u.role!="admin" and u.teach_status!="approved": raise HTTPException(403,"Approved teacher required")
    for k,v in data.model_dump(exclude_unset=True).items():
        if v is not None: setattr(cl,k,v)
    if cl.meet and not cl.meet.startswith("https://"): raise HTTPException(422,"Meeting URL must use HTTPS")
    db.commit(); return {"class":class_out(db,cl)}

@router.delete("/classes/{class_id}")
def cancel_class(class_id:int,u:User=Depends(current_user),db:Session=Depends(get_db)):
    cl=db.get(Class,class_id)
    if not cl or (cl.teacher_id!=u.id and u.role!="admin"): raise HTTPException(404,"Class not found")
    cl.status="cancelled"
    enrollments=db.scalars(select(Enrollment).where(Enrollment.class_id==class_id,Enrollment.status=="confirmed")).all()
    for e in enrollments:
        e.status="cancelled"; student=db.get(User,e.user_id); db.add(Notification(user_id=e.user_id,title="Class cancelled",message=f"{cl.title} has been cancelled."));
        if student: pass
    db.commit(); return {"ok":True,"status":"cancelled"}

@router.post("/classes/{class_id}/sessions",status_code=201)
def add_class_session(class_id:int,data:SessionIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    cl=db.get(Class,class_id)
    if not cl or cl.teacher_id!=u.id or u.teach_status!="approved": raise HTTPException(404,"Class not found")
    starts=data.starts_at.replace(tzinfo=timezone.utc) if data.starts_at.tzinfo is None else data.starts_at.astimezone(timezone.utc)
    ends=data.ends_at.replace(tzinfo=timezone.utc) if data.ends_at.tzinfo is None else data.ends_at.astimezone(timezone.utc)
    if ends<=starts or starts<now()-timedelta(minutes=1): raise HTTPException(422,"Invalid session time range")
    if data.meeting_url and not data.meeting_url.startswith("https://"): raise HTTPException(422,"Meeting URL must use HTTPS")
    s=ClassSession(class_id=class_id,starts_at=starts,ends_at=ends,meeting_url=data.meeting_url or cl.meet); db.add(s); db.commit(); db.refresh(s)
    return {"id":s.id,"starts_at":s.starts_at.isoformat(),"ends_at":s.ends_at.isoformat(),"status":s.status}

@router.get("/sessions/{session_id}")
def get_session(session_id:int,u:User=Depends(current_user),db:Session=Depends(get_db)):
    s=db.get(ClassSession,session_id)
    if not s: raise HTTPException(404,"Session not found")
    cl=db.get(Class,s.class_id)
    allowed=cl.teacher_id==u.id or u.role=="admin" or bool(db.scalar(select(Enrollment.id).where(Enrollment.class_id==cl.id,Enrollment.user_id==u.id,Enrollment.status=="confirmed")))
    if not allowed: raise HTTPException(403,"You are not enrolled in this session")
    return {"id":s.id,"class_id":s.class_id,"starts_at":s.starts_at.isoformat(),"ends_at":s.ends_at.isoformat(),"meeting_url":s.meeting_url,"status":s.status}

@router.post("/bookings/{enrollment_id}/cancel")
def cancel_booking(enrollment_id:int,u:User=Depends(current_user),db:Session=Depends(get_db)):
    e=db.get(Enrollment,enrollment_id)
    if not e or e.user_id!=u.id: raise HTTPException(404,"Booking not found")
    if e.status!="confirmed": raise HTTPException(409,"Booking cannot be cancelled")
    e.status="cancelled"; db.add(Notification(user_id=u.id,title="Booking cancelled",message="Your booking has been cancelled. Refund eligibility depends on the payment provider and policy.")); db.commit()
    return {"ok":True,"status":"cancelled","refund_status":"manual_review_required"}

@router.get("/bookings")
def my_bookings(u:User=Depends(current_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(Enrollment).where(Enrollment.user_id==u.id).order_by(Enrollment.created_at.desc())).all()
    items=[]
    for e in rows:
        cl=db.get(Class,e.class_id)
        if cl: items.append({"id":e.id,"class":class_out(db,cl),"status":e.status,"payment_status":e.payment_status,"created_at":e.created_at.isoformat()})
    return {"items":items}

@router.post("/payments/orders",status_code=201)
def create_payment_order(data:PaymentOrderIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    e=db.get(Enrollment,data.enrollment_id)
    if not e or e.user_id!=u.id: raise HTTPException(404,"Enrollment not found")
    if e.status=="cancelled": raise HTTPException(409,"Booking is cancelled")
    cl=db.get(Class,e.class_id); existing=db.scalar(select(Payment).where(Payment.enrollment_id==e.id))
    if existing and existing.status=="success": return {"payment_id":existing.id,"status":"success","already_paid":True}
    rate,commission,tax,payout=commission_breakdown(Decimal(cl.price),db)
    if existing: p=existing
    else:
        p=Payment(enrollment_id=e.id,provider=os.getenv("PAYMENT_PROVIDER","mock"),gross_amount=Decimal(cl.price),commission_rate=rate,commission_amount=commission,tax_allocation=tax,teacher_payout=payout,status="pending"); db.add(p); db.flush()
    provider=os.getenv("PAYMENT_PROVIDER","mock").lower()
    if provider=="razorpay":
        key=os.getenv("RAZORPAY_KEY_ID"); secret=os.getenv("RAZORPAY_KEY_SECRET")
        if not key or not secret: raise HTTPException(503,"Razorpay is not configured")
        try:
            response=httpx.post("https://api.razorpay.com/v1/orders",auth=(key,secret),json={"amount":int(Decimal(cl.price)*100),"currency":"INR","receipt":f"eurecaa-{p.id}","notes":{"payment_id":p.id,"enrollment_id":e.id}},timeout=20); response.raise_for_status(); order=response.json()
        except Exception: db.rollback(); raise HTTPException(502,"Unable to create payment order")
        p.provider_reference=order["id"]; db.commit()
        return {"payment_id":p.id,"provider":"razorpay","order_id":order["id"],"key_id":key,"amount":order["amount"],"currency":"INR","status":"pending"}
    if provider=="manual_upi":
        db.commit()
        return {"payment_id":p.id,"provider":"manual_upi","amount":int(Decimal(cl.price)*100),"currency":"INR","status":p.status,"class_title":cl.title}
    db.commit()
    return {"payment_id":p.id,"provider":"mock","amount":int(Decimal(cl.price)*100),"currency":"INR","status":"pending","message":"Mock checkout only; no real money is collected."}

@router.post("/payments/razorpay/verify")
def verify_razorpay_payment(data:RazorpayVerifyIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    secret=os.getenv("RAZORPAY_KEY_SECRET")
    if not secret: raise HTTPException(503,"Razorpay is not configured")
    p=db.get(Payment,data.payment_id)
    if not p: raise HTTPException(404,"Payment not found")
    e=db.get(Enrollment,p.enrollment_id)
    if e.user_id!=u.id or p.provider!="razorpay" or p.provider_reference!=data.razorpay_order_id: raise HTTPException(404,"Payment not found")
    expected=hmac.new(secret.encode(),f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,data.razorpay_signature): raise HTTPException(400,"Invalid payment signature")
    if p.status=="success": return {"ok":True,"status":"success","idempotent":True}
    p.status="success"; e.status="confirmed"; e.payment_status="success"; cl=db.get(Class,e.class_id)
    if not db.scalar(select(TeacherPayout.id).where(TeacherPayout.payment_id==p.id)):
        db.add(TeacherPayout(teacher_id=cl.teacher_id,payment_id=p.id,amount=p.teacher_payout))
        for kind,amount in (("gross",p.gross_amount),("commission",p.commission_amount),("tax",p.tax_allocation),("teacher_payout",p.teacher_payout)): db.add(TransactionLedger(payment_id=p.id,entry_type=kind,amount=amount,reference=data.razorpay_payment_id))
    notify(db,u.id,"Payment successful",f"Your booking for {cl.title} is confirmed.",u.email); db.commit()
    return {"ok":True,"status":"success"}

@router.post("/payments/manual/submit")
def submit_manual_upi_payment(data:ManualPaymentIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    """Student pays via the static UPI QR, then submits the 12-digit UTR for admin verification."""
    p=db.get(Payment,data.payment_id)
    if not p: raise HTTPException(404,"Payment not found")
    e=db.get(Enrollment,p.enrollment_id)
    if not e or e.user_id!=u.id or p.provider!="manual_upi": raise HTTPException(404,"Payment not found")
    if p.status=="success": return {"ok":True,"status":"success","idempotent":True}
    if p.status not in ("pending","rejected","submitted"): raise HTTPException(409,"Payment cannot be updated")
    clash=db.scalar(select(Payment.id).where(Payment.provider_reference==data.utr,Payment.id!=p.id))
    if clash: raise HTTPException(409,"This transaction ID has already been used")
    p.provider_reference=data.utr; p.status="submitted"; e.payment_status="submitted"
    cl=db.get(Class,e.class_id)
    notify(db,u.id,"Payment submitted",f"We received your transaction ID for {cl.title}. Your booking will be confirmed after verification.",u.email)
    db.commit()
    return {"ok":True,"status":"submitted","message":"Payment submitted. Your booking will be confirmed after verification."}

@router.get("/admin/payments/manual-pending")
def admin_manual_pending(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(Payment).where(Payment.provider=="manual_upi",Payment.status=="submitted").order_by(Payment.created_at.asc()).limit(200)).all()
    items=[]
    for p in rows:
        e=db.get(Enrollment,p.enrollment_id); cl=db.get(Class,e.class_id); st=db.get(User,e.user_id)
        items.append({"id":p.id,"student":st.name,"email":st.email,"class_title":cl.title,"amount":str(p.gross_amount),"utr":p.provider_reference})
    return {"items":items}

@router.post("/admin/payments/{payment_id}/manual-decision")
def decide_manual_upi_payment(payment_id:int,decision:str=Query(pattern="^(confirm|reject)$"),u:User=Depends(admin_user),db:Session=Depends(get_db)):
    """Admin checks the PhonePe app for the UTR and amount, then confirms or rejects."""
    p=db.get(Payment,payment_id)
    if not p or p.provider!="manual_upi": raise HTTPException(404,"Payment not found")
    if p.status!="submitted": raise HTTPException(409,"Only submitted payments can be decided")
    e=db.get(Enrollment,p.enrollment_id); cl=db.get(Class,e.class_id)
    if decision=="reject":
        p.status="rejected"; e.payment_status="rejected"
        notify(db,e.user_id,"Payment not verified",f"We could not verify your payment for {cl.title}. Please check the transaction ID and submit again.",db.get(User,e.user_id).email)
    else:
        p.status="success"; e.status="confirmed"; e.payment_status="success"
        if not db.scalar(select(TeacherPayout.id).where(TeacherPayout.payment_id==p.id)):
            db.add(TeacherPayout(teacher_id=cl.teacher_id,payment_id=p.id,amount=p.teacher_payout))
            for kind,amount in (("gross",p.gross_amount),("commission",p.commission_amount),("tax",p.tax_allocation),("teacher_payout",p.teacher_payout)): db.add(TransactionLedger(payment_id=p.id,entry_type=kind,amount=amount,reference=p.provider_reference))
        student=db.get(User,e.user_id)
        notify(db,student.id,"Payment successful",f"Your booking for {cl.title} is confirmed.",student.email)
        db.add(Notification(user_id=cl.teacher_id,title="New class booking",message=f"A student booked {cl.title}."))
    admin_log(db,u,f"manual_payment_{decision}","payment",str(p.id)); db.commit()
    return {"ok":True,"status":p.status}

@router.post("/payments/mock/complete")
def complete_mock_payment(data:MockPaymentIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    if os.getenv("APP_ENV","development")=="production" or os.getenv("PAYMENT_PROVIDER","mock")!="mock": raise HTTPException(403,"Mock payments are disabled")
    p=db.get(Payment,data.payment_id)
    if not p: raise HTTPException(404,"Payment not found")
    e=db.get(Enrollment,p.enrollment_id)
    if e.user_id!=u.id: raise HTTPException(404,"Payment not found")
    if p.status=="success": return {"ok":True,"status":"success","idempotent":True}
    if data.outcome=="pending": return {"ok":True,"status":"pending"}
    p.status=data.outcome; e.payment_status=data.outcome; e.status="confirmed" if data.outcome=="success" else "pending"
    if data.outcome=="success":
        db.add(TransactionLedger(payment_id=p.id,entry_type="gross",amount=p.gross_amount)); db.add(TransactionLedger(payment_id=p.id,entry_type="commission",amount=p.commission_amount)); db.add(TransactionLedger(payment_id=p.id,entry_type="tax",amount=p.tax_allocation)); db.add(TransactionLedger(payment_id=p.id,entry_type="teacher_payout",amount=p.teacher_payout))
        cl=db.get(Class,e.class_id); db.add(TeacherPayout(teacher_id=cl.teacher_id,payment_id=p.id,amount=p.teacher_payout)); db.add(Notification(user_id=u.id,title="Payment successful",message=f"Your booking for {cl.title} is confirmed.")); db.add(Notification(user_id=cl.teacher_id,title="New class booking",message=f"A student booked {cl.title}."))
    else: notify(db,u.id,"Payment failed","Payment did not complete. You can retry checkout.",u.email)
    db.commit(); return {"ok":True,"status":p.status,"message":"Mock payment simulated; no real money moved."}

@router.post("/payments/razorpay/webhook")
async def razorpay_webhook(request:Request, x_razorpay_signature:Optional[str]=Header(default=None), x_razorpay_event_id:Optional[str]=Header(default=None), db:Session=Depends(get_db)):
    secret=os.getenv("RAZORPAY_WEBHOOK_SECRET")
    if not secret: raise HTTPException(503,"Webhook secret is not configured")
    raw=await request.body()
    expected=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    if not x_razorpay_signature or not hmac.compare_digest(expected,x_razorpay_signature): raise HTTPException(400,"Invalid webhook signature")
    try: payload=json.loads(raw)
    except ValueError: raise HTTPException(400,"Invalid webhook JSON")
    event_id=str(x_razorpay_event_id or payload.get("event_id") or payload.get("id") or "")
    if not event_id: raise HTTPException(400,"Webhook event ID missing; configure X-Razorpay-Event-Id forwarding")
    if db.scalar(select(PaymentEvent).where(PaymentEvent.event_id==event_id)): return {"ok":True,"duplicate":True}
    entity=payload.get("payload",{}).get("payment",{}).get("entity",{}); order_id=entity.get("order_id"); p=db.scalar(select(Payment).where(Payment.provider_reference==order_id))
    db.add(PaymentEvent(provider="razorpay",event_id=event_id,payment_id=p.id if p else None,payload=json.dumps(payload)))
    if p and payload.get("event")=="payment.captured" and p.status!="success":
        p.status="success"; e=db.get(Enrollment,p.enrollment_id); e.status="confirmed"; e.payment_status="success"; cl=db.get(Class,e.class_id)
        db.add(TeacherPayout(teacher_id=cl.teacher_id,payment_id=p.id,amount=p.teacher_payout));
        for kind,amount in (("gross",p.gross_amount),("commission",p.commission_amount),("tax",p.tax_allocation),("teacher_payout",p.teacher_payout)): db.add(TransactionLedger(payment_id=p.id,entry_type=kind,amount=amount,reference=event_id))
        db.add(Notification(user_id=e.user_id,title="Payment successful",message=f"Your booking for {cl.title} is confirmed."))
    elif p and payload.get("event")=="payment.failed": p.status="failed"; e=db.get(Enrollment,p.enrollment_id); e.payment_status="failed"
    db.commit(); return {"ok":True,"processed":bool(p)}

@router.post("/notifications/read-all")
def read_all_notifications(u:User=Depends(current_user),db:Session=Depends(get_db)):
    db.query(Notification).filter(Notification.user_id==u.id,Notification.is_read.is_(False)).update({Notification.is_read:True}); db.commit(); return {"ok":True}

@router.get("/dashboard/student")
def student_dashboard(u:User=Depends(current_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(Enrollment).where(Enrollment.user_id==u.id).order_by(Enrollment.created_at.desc())).all(); bookings=[]; payments=[]
    for e in rows:
        cl=db.get(Class,e.class_id)
        if cl: bookings.append({"enrollment_id":e.id,"class":class_out(db,cl),"status":e.status,"payment_status":e.payment_status})
        p=db.scalar(select(Payment).where(Payment.enrollment_id==e.id))
        if p: payments.append({"id":p.id,"amount":str(p.gross_amount),"status":p.status,"created_at":p.created_at.isoformat()})
    return {"profile":user_out(u),"verification_status":u.verification_status,"bookings":bookings,"payments":payments,"upcoming_count":sum(x["status"]=="confirmed" for x in bookings)}

@router.get("/dashboard/teacher")
def teacher_dashboard(u:User=Depends(current_user),db:Session=Depends(get_db)):
    if u.teach_status!="approved": return {"application_status":u.teach_status,"classes":[],"earnings":"0.00","payouts":[]}
    classes=db.scalars(select(Class).where(Class.teacher_id==u.id).order_by(Class.created_at.desc())).all(); payouts=db.scalars(select(TeacherPayout).where(TeacherPayout.teacher_id==u.id).order_by(TeacherPayout.created_at.desc())).all()
    return {"application_status":"approved","classes":[class_out(db,c) for c in classes],"earnings":str(sum((p.amount for p in payouts),Decimal("0.00"))),"payouts":[{"id":p.id,"amount":str(p.amount),"status":p.status,"created_at":p.created_at.isoformat()} for p in payouts]}

@router.post("/sessions/{session_id}/attendance")
def mark_attendance(session_id:int,student_id:int=Query(gt=0),attended:bool=True,u:User=Depends(current_user),db:Session=Depends(get_db)):
    session=db.get(ClassSession,session_id)
    if not session: raise HTTPException(404,"Session not found")
    cl=db.get(Class,session.class_id)
    if cl.teacher_id!=u.id and u.role!="admin": raise HTTPException(403,"Only the class teacher or admin can mark attendance")
    enrollment=db.scalar(select(Enrollment).where(Enrollment.class_id==cl.id,Enrollment.user_id==student_id,Enrollment.status=="confirmed"))
    if not enrollment: raise HTTPException(404,"Confirmed enrollment not found")
    row=db.scalar(select(SessionAttendance).where(SessionAttendance.session_id==session_id,SessionAttendance.student_id==student_id))
    if row: row.attended=attended; row.marked_by=u.id; row.marked_at=now()
    else: db.add(SessionAttendance(session_id=session_id,student_id=student_id,attended=attended,marked_by=u.id))
    db.commit(); return {"ok":True,"attended":attended}

@router.post("/reviews",status_code=201)
def review_completed(data:ReviewInV1,u:User=Depends(current_user),db:Session=Depends(get_db)):
    e=db.get(Enrollment,data.enrollment_id)
    if not e or e.user_id!=u.id or e.status!="completed": raise HTTPException(403,"Reviews are allowed only for completed classes you attended")
    attended=db.scalar(select(SessionAttendance.id).join(ClassSession,SessionAttendance.session_id==ClassSession.id).where(ClassSession.class_id==e.class_id,SessionAttendance.student_id==u.id,SessionAttendance.attended.is_(True)))
    if not attended: raise HTTPException(403,"Attendance must be confirmed before reviewing")
    if db.scalar(select(Review).where(Review.user_id==u.id,Review.class_id==e.class_id)): raise HTTPException(409,"Review already submitted")
    db.add(Review(user_id=u.id,class_id=e.class_id,rating=data.rating,comment=data.comment.strip())); db.commit(); return {"ok":True}

@router.post("/contact",status_code=201)
def contact(data:ContactIn,db:Session=Depends(get_db)):
    row=ContactSubmission(name=data.name,email=str(data.email).lower(),phone=data.phone,subject=data.subject,message=data.message); db.add(row); db.commit()
    try: send_email(row.email,"We received your EURECAA message","Thank you. Our team has received your message.")
    except Exception: pass
    return {"ok":True,"id":row.id,"message":"Your message has been received."}

@router.post("/interest",status_code=201)
def interest(data:InterestIn,db:Session=Depends(get_db)):
    row=InterestSubmission(name=data.name,email=str(data.email).lower(),college=data.college,skills=json.dumps(data.skills)); db.add(row); db.commit(); return {"ok":True,"id":row.id}

@router.get("/skills")
def list_skills(category_id:Optional[int]=None,db:Session=Depends(get_db)):
    stmt=select(Skill).where(Skill.is_active.is_(True)).order_by(Skill.name)
    if category_id: stmt=stmt.where(Skill.category_id==category_id)
    return {"items":[{"id":x.id,"name":x.name,"category_id":x.category_id} for x in db.scalars(stmt).all()]}

@router.post("/admin/skills",status_code=201)
def create_skill(name:str=Query(min_length=2,max_length=100),category_id:Optional[int]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    if category_id and not db.get(SkillCategory,category_id): raise HTTPException(404,"Category not found")
    row=Skill(name=name.strip(),category_id=category_id); db.add(row)
    try: db.commit()
    except Exception: db.rollback(); raise HTTPException(409,"Skill already exists")
    admin_log(db,u,"skill_created","skill",str(row.id)); db.commit(); return {"id":row.id,"name":row.name}

@router.put("/profiles/me/skills")
def set_my_skills(skills_to_learn:list[int]=[],skills_to_teach:list[int]=[],u:User=Depends(current_user),db:Session=Depends(get_db)):
    if len(skills_to_learn)>3 or len(skills_to_teach)>3: raise HTTPException(422,"Select up to three skills in each list")
    db.query(UserSkill).filter(UserSkill.user_id==u.id).delete()
    for skill_id in set(skills_to_learn):
        if not db.get(Skill,skill_id): raise HTTPException(404,f"Skill {skill_id} not found")
        db.add(UserSkill(user_id=u.id,skill_id=skill_id,skill_type="learn"))
    for skill_id in set(skills_to_teach):
        if not db.get(Skill,skill_id): raise HTTPException(404,f"Skill {skill_id} not found")
        db.add(UserSkill(user_id=u.id,skill_id=skill_id,skill_type="teach"))
    db.commit(); return {"ok":True,"learn":len(set(skills_to_learn)),"teach":len(set(skills_to_teach))}

@router.get("/categories")
def categories(db:Session=Depends(get_db)):
    rows=db.scalars(select(SkillCategory).where(SkillCategory.is_active.is_(True)).order_by(SkillCategory.name)).all()
    return {"items":[{"id":x.id,"name":x.name,"description":x.description} for x in rows]}

@router.post("/admin/categories",status_code=201)
def create_category(name:str=Query(min_length=2,max_length=100),description:Optional[str]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    row=SkillCategory(name=name.strip(),description=description); db.add(row)
    try: db.commit()
    except Exception: db.rollback(); raise HTTPException(409,"Category already exists")
    admin_log(db,u,"category_created","skill_category",str(row.id)); db.commit(); return {"id":row.id,"name":row.name}

@router.get("/admin/teacher-applications")
def teacher_applications(status:str=Query(default="pending",pattern="^(pending|approved|rejected|all)$"),u:User=Depends(admin_user),db:Session=Depends(get_db)):
    stmt=select(TeacherProfile).order_by(TeacherProfile.submitted_at.desc())
    if status!="all": stmt=stmt.where(TeacherProfile.status==status)
    return {"items":[{"id":p.id,"user":user_out(db.get(User,p.user_id)),"institution":p.institution,"designation":p.designation,"qualifications":p.qualifications,"skills":json.loads(p.skills),"languages":json.loads(p.languages),"status":p.status,"rejection_reason":p.rejection_reason} for p in db.scalars(stmt.limit(200)).all()]}

@router.post("/admin/teacher-applications/{application_id}/decision")
def decide_teacher_application(application_id:int,decision:str=Query(pattern="^(approved|rejected)$"),reason:Optional[str]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    p=db.get(TeacherProfile,application_id)
    if not p or p.status!="pending": raise HTTPException(404,"Pending application not found")
    p.status=decision; p.rejection_reason=reason if decision=="rejected" else None; p.reviewed_at=now(); user=db.get(User,p.user_id); user.teach_status=decision
    notify(db,user.id,"Teacher application update",f"Your application was {decision}."+(f" Reason: {reason}" if reason else ""),user.email); admin_log(db,u,f"teacher_{decision}","teacher_profile",str(p.id)); db.commit(); return {"ok":True,"status":decision}

@router.get("/admin/payments")
def admin_payments(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(500)).all()
    return {"items":[{"id":p.id,"enrollment_id":p.enrollment_id,"provider":p.provider,"reference":p.provider_reference,"gross":str(p.gross_amount),"commission":str(p.commission_amount),"tax":str(p.tax_allocation),"teacher_payout":str(p.teacher_payout),"status":p.status} for p in rows]}

@router.get("/admin/payouts")
def admin_payouts(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(TeacherPayout).order_by(TeacherPayout.created_at.desc()).limit(500)).all()
    return {"items":[{"id":p.id,"teacher_id":p.teacher_id,"payment_id":p.payment_id,"amount":str(p.amount),"status":p.status,"reference":p.provider_reference} for p in rows]}

@router.patch("/admin/payouts/{payout_id}")
def update_payout(payout_id:int,data:PayoutDecisionIn,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    p=db.get(TeacherPayout,payout_id)
    if not p: raise HTTPException(404,"Payout not found")
    p.status=data.status; p.provider_reference=data.provider_reference; p.paid_at=now() if data.status=="paid" else None
    teacher=db.get(User,p.teacher_id); notify(db,p.teacher_id,"Payout update",f"Your payout status is {data.status}.",teacher.email if teacher else None); admin_log(db,u,"payout_updated","teacher_payout",str(p.id)); db.commit(); return {"ok":True,"status":p.status}

@router.get("/admin/overview/full")
def admin_full_overview(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    payments=db.scalars(select(Payment).where(Payment.status=="success")).all()
    skills=db.execute(select(Class.skill,func.count(Class.id)).group_by(Class.skill).order_by(func.count(Class.id).desc()).limit(10)).all()
    return {"users":db.scalar(select(func.count(User.id))) or 0,"students":db.scalar(select(func.count(User.id)).where(User.role.in_(["student","both"]))) or 0,"teachers":db.scalar(select(func.count(User.id)).where(User.teach_status=="approved")) or 0,"pending_teachers":db.scalar(select(func.count(TeacherProfile.id)).where(TeacherProfile.status=="pending")) or 0,"classes":db.scalar(select(func.count(Class.id))) or 0,"enrollments":db.scalar(select(func.count(Enrollment.id))) or 0,"transactions":len(payments),"gross_collected":str(sum((p.gross_amount for p in payments),Decimal("0.00"))),"commission_collected":str(sum((p.commission_amount for p in payments),Decimal("0.00"))),"tax_allocated":str(sum((p.tax_allocation for p in payments),Decimal("0.00"))),"teacher_payouts":str(sum((p.teacher_payout for p in payments),Decimal("0.00"))),"top_skills":[{"skill":s,"classes":n} for s,n in skills]}

@router.post("/admin/users/{user_id}/activate")
def activate_user(user_id:int,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    target=db.get(User,user_id)
    if not target: raise HTTPException(404,"User not found")
    target.is_active=True; admin_log(db,u,"user_activated","user",str(user_id)); db.commit(); return {"ok":True}

@router.get("/admin/commission-rules")
def get_commission_rules(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    r=db.get(CommissionRule,1)
    if not r: return {"threshold":"1000.00","rate_up_to":"0.23","rate_above":"0.27","tax_rate":"0.03","tax_base":"gross","source":"environment defaults"}
    return {"threshold":str(r.threshold),"rate_up_to":str(r.rate_up_to),"rate_above":str(r.rate_above),"tax_rate":str(r.tax_rate),"tax_base":r.tax_base,"source":"database"}

@router.patch("/admin/commission-rules")
def update_commission_rules(payload:dict,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    try:
        threshold=Decimal(str(payload.get("threshold",1000))); low=Decimal(str(payload.get("rate_up_to",0.23))); high=Decimal(str(payload.get("rate_above",0.27))); tax=Decimal(str(payload.get("tax_rate",0.03))); base=str(payload.get("tax_base","gross"))
        if threshold<=0 or not (0<=low<=1 and 0<=high<=1 and 0<=tax<=1) or base not in ("gross","commission"): raise ValueError()
    except Exception: raise HTTPException(422,"Invalid commission configuration")
    r=db.get(CommissionRule,1)
    if not r: r=CommissionRule(id=1,threshold=threshold,rate_up_to=low,rate_above=high,tax_rate=tax,tax_base=base); db.add(r)
    else: r.threshold=threshold; r.rate_up_to=low; r.rate_above=high; r.tax_rate=tax; r.tax_base=base
    admin_log(db,u,"commission_rules_updated","commission_rule","1"); db.commit()
    return {"threshold":str(threshold),"rate_up_to":str(low),"rate_above":str(high),"tax_rate":str(tax),"tax_base":base}

@router.post("/support/issues",status_code=201)
def create_support_issue(data:SupportIssueIn,u:User=Depends(current_user),db:Session=Depends(get_db)):
    row=SupportIssue(user_id=u.id,subject=data.subject,description=data.description); db.add(row); db.commit(); db.refresh(row); return {"id":row.id,"status":row.status}

@router.get("/admin/support/issues")
def admin_support_issues(status:str=Query(default="open",pattern="^(open|in_progress|resolved|all)$"),u:User=Depends(admin_user),db:Session=Depends(get_db)):
    stmt=select(SupportIssue).order_by(SupportIssue.created_at.desc())
    if status!="all": stmt=stmt.where(SupportIssue.status==status)
    return {"items":[{"id":x.id,"user_id":x.user_id,"subject":x.subject,"description":x.description,"status":x.status,"admin_notes":x.admin_notes,"created_at":x.created_at.isoformat()} for x in db.scalars(stmt.limit(200)).all()]}

@router.patch("/admin/support/issues/{issue_id}")
def update_support_issue(issue_id:int,status:str=Query(pattern="^(open|in_progress|resolved)$"),notes:Optional[str]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    row=db.get(SupportIssue,issue_id)
    if not row: raise HTTPException(404,"Issue not found")
    row.status=status; row.admin_notes=notes; admin_log(db,u,"support_issue_updated","support_issue",str(issue_id)); db.commit(); return {"ok":True,"status":row.status}

@router.get("/admin/contact")
def admin_contacts(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(ContactSubmission).order_by(ContactSubmission.created_at.desc()).limit(200)).all()
    return {"items":[{"id":x.id,"name":x.name,"email":x.email,"subject":x.subject,"message":x.message,"status":x.status,"created_at":x.created_at.isoformat()} for x in rows]}

@router.post("/admin/sessions/send-reminders")
def send_session_reminders(x_cron_secret:Optional[str]=Header(default=None),db:Session=Depends(get_db)):
    secret=os.getenv("CRON_SECRET")
    if not secret or not x_cron_secret or not hmac.compare_digest(secret,x_cron_secret): raise HTTPException(403,"Forbidden")
    start=now()+timedelta(minutes=50); end=now()+timedelta(minutes=70)
    ended=db.scalars(select(ClassSession).where(ClassSession.status=="scheduled",ClassSession.ends_at<=now())).all()
    touched=set()
    for session in ended:
        session.status="completed"; touched.add(session.class_id)
    for class_id in touched:
        remaining=db.scalar(select(func.count(ClassSession.id)).where(ClassSession.class_id==class_id,ClassSession.status=="scheduled")) or 0
        if remaining==0: db.query(Enrollment).filter(Enrollment.class_id==class_id,Enrollment.status=="confirmed").update({Enrollment.status:"completed"})
    rows=db.scalars(select(ClassSession).where(ClassSession.status=="scheduled",ClassSession.reminder_sent_at.is_(None),ClassSession.starts_at>=start,ClassSession.starts_at<=end)).all(); sent=0
    for s in rows:
        cl=db.get(Class,s.class_id); enrollments=db.scalars(select(Enrollment).where(Enrollment.class_id==cl.id,Enrollment.status=="confirmed")).all()
        for e in enrollments:
            notify(db,e.user_id,"Upcoming EURECAA class",f"{cl.title} starts at {s.starts_at.isoformat()}. Open your dashboard to access the session.",db.get(User,e.user_id).email); sent+=1
        s.reminder_sent_at=now()
    db.commit(); return {"ok":True,"sessions":len(rows),"notifications":sent}

@router.get("/teacher/earnings")
def teacher_earnings(u:User=Depends(current_user),db:Session=Depends(get_db)):
    rows=db.scalars(select(TeacherPayout).where(TeacherPayout.teacher_id==u.id).order_by(TeacherPayout.created_at.desc())).all()
    return {"total":str(sum((x.amount for x in rows),Decimal("0.00"))),"items":[{"id":x.id,"amount":str(x.amount),"status":x.status,"created_at":x.created_at.isoformat()} for x in rows]}

app.include_router(router)
