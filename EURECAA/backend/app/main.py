from __future__ import annotations
import os, re, secrets, hashlib, hmac
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

import jwt
from fastapi import FastAPI, Depends, HTTPException, Header, Query, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from sqlalchemy import (create_engine, String, Integer, Text, Boolean, DateTime, ForeignKey,
                        Numeric, UniqueConstraint, Index, func, select, or_)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session
from sqlalchemy.exc import IntegrityError

DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///./eurecaa_dev.db')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql+psycopg://', 1)
elif DATABASE_URL.startswith('postgresql://'):
    DATABASE_URL = DATABASE_URL.replace('postgresql://', 'postgresql+psycopg://', 1)
SECRET_KEY = os.getenv('SECRET_KEY', 'dev-only-change-this-secret-before-deployment')
TOKEN_MINUTES = int(os.getenv('ACCESS_TOKEN_MINUTES', '720'))
ALLOW_DEMO_CHECKOUT = os.getenv('ALLOW_DEMO_CHECKOUT', 'true').lower() == 'true'
connect_args = {'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

class Base(DeclarativeBase): pass

def now(): return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    college: Mapped[str] = mapped_column(String(180))
    course: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    year: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default='student')
    password_hash: Mapped[str] = mapped_column(String(255))
    password_salt: Mapped[str] = mapped_column(String(64))
    teach_status: Mapped[str] = mapped_column(String(20), default='none')
    faculty_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verification_method: Mapped[str] = mapped_column(String(30), default='college_email')
    verification_status: Mapped[str] = mapped_column(String(20), default='pending')
    interests: Mapped[str] = mapped_column(Text, default='[]')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    classes: Mapped[list['Class']] = relationship(back_populates='teacher')

class Class(Base):
    __tablename__ = 'classes'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(180))
    skill: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str] = mapped_column(Text)
    price: Mapped[int] = mapped_column(Integer)
    seats: Mapped[int] = mapped_column(Integer)
    sessions: Mapped[int] = mapped_column(Integer, default=1)
    when_text: Mapped[str] = mapped_column(String(180))
    meet: Mapped[str] = mapped_column(String(500))
    calendar: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    language: Mapped[str] = mapped_column(String(60), default='English')
    status: Mapped[str] = mapped_column(String(20), default='published')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    teacher: Mapped[User] = relationship(back_populates='classes')

class Enrollment(Base):
    __tablename__ = 'enrollments'
    __table_args__ = (UniqueConstraint('user_id','class_id', name='uq_enrollment_user_class'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey('classes.id', ondelete='CASCADE'), index=True)
    payment_status: Mapped[str] = mapped_column(String(30), default='pending')
    status: Mapped[str] = mapped_column(String(30), default='confirmed')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Review(Base):
    __tablename__ = 'reviews'
    __table_args__ = (UniqueConstraint('user_id','class_id', name='uq_review_user_class'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    class_id: Mapped[int] = mapped_column(ForeignKey('classes.id', ondelete='CASCADE'), index=True)
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class VerificationDocument(Base):
    __tablename__ = 'verification_documents'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    document_name: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default='pending')
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey('users.id'), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Payment(Base):
    __tablename__ = 'payments'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey('enrollments.id', ondelete='CASCADE'), unique=True)
    provider: Mapped[str] = mapped_column(String(40), default='demo')
    provider_reference: Mapped[Optional[str]] = mapped_column(String(180), nullable=True, unique=True)
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(10,2))
    commission_rate: Mapped[Decimal] = mapped_column(Numeric(5,2))
    commission_amount: Mapped[Decimal] = mapped_column(Numeric(10,2))
    tax_allocation: Mapped[Decimal] = mapped_column(Numeric(10,2))
    teacher_payout: Mapped[Decimal] = mapped_column(Numeric(10,2))
    status: Mapped[str] = mapped_column(String(30), default='pending')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Notification(Base):
    __tablename__ = 'notifications'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(180))
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class AdminLog(Base):
    __tablename__ = 'admin_logs'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

Index('ix_classes_status_created', Class.status, Class.created_at)

class SignupIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    college: str = Field(min_length=2, max_length=180)
    year: str = Field(min_length=1, max_length=40)
    role: str = 'student'
    faculty_email: Optional[EmailStr] = None
    phone: str = Field(pattern=r'^\+?[0-9]{10,15}$')
    course: str = Field(min_length=2, max_length=120)
    interests: list[str] = Field(default_factory=list, max_length=3)
    preferred_languages: list[str] = Field(default_factory=lambda: ['English'], max_length=10)
class LoginIn(BaseModel): email: EmailStr; password: str
class ClassIn(BaseModel):
    title: str = Field(min_length=6, max_length=180)
    skill: str = Field(default='General', max_length=100)
    description: str = Field(min_length=20, max_length=10000)
    price: int = Field(ge=29, le=100000)
    seats: int = Field(ge=1, le=500)
    sessions: int = Field(ge=1, le=100)
    when_text: str = Field(min_length=2, max_length=180)
    meet: str = Field(min_length=8, max_length=500)
    calendar: Optional[str] = None
    language: str = 'English'
class EnrollIn(BaseModel): class_id: int
class ReviewIn(BaseModel): class_id: int; rating: int = Field(ge=1, le=5); comment: str = Field(min_length=5, max_length=3000)
class DecisionIn(BaseModel): user_id: int; decision: str; reason: Optional[str] = None
class VerificationDecisionIn(BaseModel): user_id: int; decision: str; reason: Optional[str] = None

app = FastAPI(title='EURECAA API', version='1.0.0', description='Backend API for the EURECAA student skill-sharing platform')
origins = [x.strip() for x in os.getenv('CORS_ORIGINS','http://localhost:5173').split(',') if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=['*'], allow_headers=['*'])

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

def hash_password(password: str, salt: Optional[str] = None):
    from argon2 import PasswordHasher
    return PasswordHasher().hash(password), ''

def user_out(u: User):
    import json
    return {'id':u.id,'name':u.name,'email':u.email,'phone':u.phone,'college':u.college,'course':u.course,'year':u.year,'role':u.role,'teach_status':u.teach_status,'faculty_email':u.faculty_email,'verification_method':u.verification_method,'verification_status':u.verification_status,'interests':json.loads(u.interests or '[]'),'created_at':u.created_at.isoformat() if u.created_at else None}

def issue_token(u: User):
    exp = now() + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({'sub':str(u.id),'jti':secrets.token_hex(24),'iat':now(),'exp':exp}, SECRET_KEY, algorithm='HS256')

def current_user(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if not authorization or not authorization.startswith('Bearer '): raise HTTPException(401,'Please sign in')
    try:
        payload = jwt.decode(authorization[7:], SECRET_KEY, algorithms=['HS256'])
        uid = int(payload['sub'])
        from app.complete import RevokedToken
        if payload.get('jti') and db.get(RevokedToken, payload['jti']): raise HTTPException(401,'Session has been revoked')
    except HTTPException: raise
    except Exception: raise HTTPException(401,'Session expired. Please sign in again.')
    u = db.get(User, uid)
    if not u or not u.is_active: raise HTTPException(401,'Account unavailable')
    if os.getenv('APP_ENV','development') == 'production' and u.verification_status != 'approved':
        raise HTTPException(403,'Verify your college email or submit a document before using protected features')
    return u

def admin_user(u: User = Depends(current_user)):
    if u.role != 'admin': raise HTTPException(403,'Admin only')
    return u

def class_out(db: Session, cl: Class):
    enrolled = db.scalar(select(func.count(Enrollment.id)).where(Enrollment.class_id==cl.id)) or 0
    rating = db.scalar(select(func.avg(Review.rating)).where(Review.class_id==cl.id))
    return {'id':cl.id,'teacher_id':cl.teacher_id,'title':cl.title,'skill':cl.skill,'description':cl.description,'price':cl.price,'seats':cl.seats,'sessions':cl.sessions,'when_text':cl.when_text,'language':cl.language,'status':cl.status,'teacher':cl.teacher.name,'college':cl.teacher.college,'enrolled':enrolled,'rating':round(float(rating),1) if rating is not None else None,'created_at':cl.created_at.isoformat() if cl.created_at else None}

def commission_breakdown(gross: Decimal, db: Optional[Session] = None):
    # Defaults mirror the SRS. The tax base is deliberately configurable pending finance approval.
    threshold = Decimal(os.getenv('COMMISSION_THRESHOLD_INR', '1000'))
    low = Decimal(os.getenv('COMMISSION_RATE_UP_TO_THRESHOLD', '0.23'))
    high = Decimal(os.getenv('COMMISSION_RATE_ABOVE_THRESHOLD', '0.27'))
    tax_rate = Decimal(os.getenv('TAX_ALLOCATION_RATE', '0.03'))
    tax_base_name = os.getenv('TAX_ALLOCATION_BASE', 'gross').lower()
    if db is not None:
        from app.complete import CommissionRule
        rule = db.get(CommissionRule, 1)
        if rule:
            threshold, low, high, tax_rate, tax_base_name = rule.threshold, rule.rate_up_to, rule.rate_above, rule.tax_rate, rule.tax_base
    rate = low if gross <= threshold else high
    commission = (gross * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    tax_base = commission if tax_base_name == 'commission' else gross
    tax = (tax_base * tax_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    payout = gross - commission - tax
    if payout < 0: raise ValueError('Commission and tax exceed the gross amount')
    return rate*100, commission, tax, payout

@app.get('/health')
def health(): return {'status':'ok','service':'eurecaa-api'}
@app.get('/')
def root(): return {'name':'EURECAA API','docs':'/docs','health':'/health'}

# Compatibility endpoints used by the supplied React MVP.
@app.get('/api/classes')
def list_classes(q: Optional[str]=None, skill: Optional[str]=None, language: Optional[str]=None, page:int=1, per_page:int=Query(default=24,ge=1,le=100), db: Session=Depends(get_db)):
    stmt = select(Class).join(User).where(Class.status=='published')
    if q: stmt = stmt.where(or_(Class.title.ilike(f'%{q}%'), Class.skill.ilike(f'%{q}%'), User.name.ilike(f'%{q}%')))
    if skill and skill.lower()!='all': stmt=stmt.where(Class.skill==skill)
    if language: stmt=stmt.where(Class.language==language)
    total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items=db.scalars(stmt.order_by(Class.id.desc()).offset((page-1)*per_page).limit(per_page)).all()
    return {'classes':[class_out(db,x) for x in items],'pagination':{'page':page,'per_page':per_page,'total':total,'pages':(total+per_page-1)//per_page}}

@app.post('/api/signup', status_code=201)
def signup(data: SignupIn, db: Session=Depends(get_db)):
    email=str(data.email).lower().strip(); domain=email.split('@')[-1]
    if data.role not in ('student','teacher','both'): raise HTTPException(422,'Invalid role')
    college_domain=bool(re.search(r'(\.edu(?:\.[a-z]{2})?|\.ac\.[a-z]{2})$',domain))
    if data.role!='student' and (not data.faculty_email or str(data.faculty_email).lower()==email): raise HTTPException(422,'A separate faculty approver email is required for teacher approval')
    digest,salt=hash_password(data.password)
    u=User(name=data.name.strip(),email=email,college=data.college.strip(),year=data.year,role=data.role,password_hash=digest,password_salt=salt,teach_status='pending' if data.role in ('teacher','both') else 'none',faculty_email=str(data.faculty_email).lower() if data.faculty_email else None,interests=__import__('json').dumps(data.interests),phone=data.phone,course=data.course,verification_status='pending',verification_method='college_email' if college_domain else 'manual_document')
    db.add(u)
    try: db.commit(); db.refresh(u)
    except IntegrityError: db.rollback(); raise HTTPException(409,'An account with this email already exists')
    from app.complete import create_and_send_otp, UserProfile
    db.add(UserProfile(user_id=u.id, preferred_languages=__import__('json').dumps(data.preferred_languages), skills_to_learn=__import__('json').dumps(data.interests)))
    db.commit()
    otp_info=create_and_send_otp(email,db) if college_domain else {}
    token=issue_token(u)
    result={'token':token,'user':user_out(u),'verification_method':u.verification_method,'message':'Account created. Verify your college email.' if college_domain else 'Account created. Upload your college fee slip or ID card for manual verification.'}
    if otp_info.get('development_otp'): result['development_otp']=otp_info['development_otp']
    return result

@app.post('/api/login')
def login(data: LoginIn, db: Session=Depends(get_db)):
    u=db.scalar(select(User).where(User.email==str(data.email).lower()))
    if not u: raise HTTPException(403,'Invalid credentials')
    if u.password_hash.startswith('$argon2'):
        from argon2 import PasswordHasher, exceptions as argon_exc
        try: PasswordHasher().verify(u.password_hash,data.password)
        except argon_exc.VerifyMismatchError: raise HTTPException(403,'Invalid credentials')
    else:
        digest=hashlib.pbkdf2_hmac('sha256', data.password.encode(), bytes.fromhex(u.password_salt), 260000).hex()
        if not hmac.compare_digest(digest,u.password_hash): raise HTTPException(403,'Invalid credentials')
    return {'token':issue_token(u),'user':user_out(u)}

@app.get('/api/me')
def get_me(authorization: Optional[str]=Header(default=None), db: Session=Depends(get_db)):
    if not authorization or not authorization.startswith('Bearer '): return {'user':None}
    try:
        payload=jwt.decode(authorization[7:],SECRET_KEY,algorithms=['HS256'])
        from app.complete import RevokedToken
        if payload.get('jti') and db.get(RevokedToken,payload['jti']): return {'user':None}
        u=db.get(User,int(payload['sub']))
        return {'user':user_out(u) if u and u.is_active else None}
    except Exception: return {'user':None}

@app.post('/api/logout')
def logout(authorization: Optional[str]=Header(default=None), u: User=Depends(current_user), db: Session=Depends(get_db)):
    if authorization and authorization.startswith('Bearer '):
        try:
            payload=jwt.decode(authorization[7:],SECRET_KEY,algorithms=['HS256'])
            if payload.get('jti'):
                from app.complete import RevokedToken
                db.add(RevokedToken(jti=payload['jti'],expires_at=datetime.fromtimestamp(payload['exp'],timezone.utc))); db.commit()
        except Exception: db.rollback()
    return {'ok':True,'message':'Session invalidated.'}

@app.post('/api/classes', status_code=201)
def create_class(data: ClassIn, u: User=Depends(current_user), db: Session=Depends(get_db)):
    if u.teach_status!='approved' and u.role!='admin': raise HTTPException(403,'Teacher approval required to publish classes')
    if not data.meet.startswith('https://'): raise HTTPException(422,'A valid HTTPS meeting URL is required')
    cl=Class(teacher_id=u.id,**data.model_dump()); db.add(cl); db.commit(); db.refresh(cl)
    return {'id':cl.id,'class':class_out(db,cl)}

@app.post('/api/enroll', status_code=201)
def enroll(data: EnrollIn, u: User=Depends(current_user), db: Session=Depends(get_db)):
    cl=db.scalar(select(Class).where(Class.id==data.class_id).with_for_update())
    if not cl or cl.status!='published': raise HTTPException(404,'Class not found or unavailable')
    if cl.teacher_id==u.id: raise HTTPException(400,'Cannot enroll in your own class')
    existing=db.scalar(select(Enrollment).where(Enrollment.user_id==u.id,Enrollment.class_id==cl.id))
    if existing: raise HTTPException(409,'Already enrolled')
    count=db.scalar(select(func.count(Enrollment.id)).where(Enrollment.class_id==cl.id,Enrollment.status.in_(['pending','confirmed']))) or 0
    if count>=cl.seats: raise HTTPException(409,'Class is full')
    enrollment=Enrollment(user_id=u.id,class_id=cl.id,payment_status='demo' if ALLOW_DEMO_CHECKOUT else 'pending',status='confirmed' if ALLOW_DEMO_CHECKOUT else 'pending')
    db.add(enrollment); db.flush()
    if ALLOW_DEMO_CHECKOUT:
        gross=Decimal(cl.price); rate,commission,tax,payout=commission_breakdown(gross, db)
        db.add(Payment(enrollment_id=enrollment.id,gross_amount=gross,commission_rate=rate,commission_amount=commission,tax_allocation=tax,teacher_payout=payout,status='demo',provider='demo'))
    db.commit()
    return {'ok':True,'enrollment_id':enrollment.id,'payment_status':'demo' if ALLOW_DEMO_CHECKOUT else 'pending','message':'Demo enrollment saved. No real payment was collected.' if ALLOW_DEMO_CHECKOUT else 'Enrollment created. Complete payment to confirm.'}

@app.post('/api/reviews', status_code=201)
def create_review(data: ReviewIn, u: User=Depends(current_user), db: Session=Depends(get_db)):
    enrollment=db.scalar(select(Enrollment).where(Enrollment.user_id==u.id,Enrollment.class_id==data.class_id))
    if not enrollment or enrollment.status!='completed': raise HTTPException(403,'Only students who completed the class can review')
    from app.complete import ClassSession, SessionAttendance
    attended=db.scalar(select(SessionAttendance.id).join(ClassSession,SessionAttendance.session_id==ClassSession.id).where(ClassSession.class_id==data.class_id,SessionAttendance.student_id==u.id,SessionAttendance.attended.is_(True)))
    if not attended: raise HTTPException(403,'Attendance must be confirmed before reviewing')
    if db.scalar(select(Review).where(Review.user_id==u.id,Review.class_id==data.class_id)): raise HTTPException(409,'You have already reviewed this class')
    db.add(Review(user_id=u.id,class_id=data.class_id,rating=data.rating,comment=data.comment.strip())); db.commit()
    return {'ok':True}

@app.get('/api/dashboard')
def dashboard(u: User=Depends(current_user), db: Session=Depends(get_db)):
    joined_rows=db.scalars(select(Enrollment).where(Enrollment.user_id==u.id).order_by(Enrollment.id.desc())).all()
    joined=[]
    for e in joined_rows:
        cl=db.get(Class,e.class_id)
        if cl:
            item=class_out(db,cl); item['payment_status']=e.payment_status; item['enrollment_status']=e.status; item['enrollment_id']=e.id
            if e.status=='confirmed' and e.payment_status in ('demo','success'):
                item['meet']=cl.meet; item['calendar']=cl.calendar
            joined.append(item)
    teaching=db.scalars(select(Class).where(Class.teacher_id==u.id).order_by(Class.id.desc())).all()
    teaching_items=[class_out(db,x) | {'meet':x.meet,'calendar':x.calendar} for x in teaching]
    return {'joined':joined,'teaching':teaching_items}

@app.get('/api/admin/pending')
def admin_pending(u: User=Depends(admin_user), db: Session=Depends(get_db)):
    pending=db.scalars(select(User).where(User.teach_status=='pending').order_by(User.created_at)).all()
    return {'pending':[user_out(x) for x in pending]}

@app.post('/api/admin/approve')
def admin_approve(data: DecisionIn, u: User=Depends(admin_user), db: Session=Depends(get_db)):
    if data.decision not in ('approved','rejected'): raise HTTPException(422,'Decision must be approved or rejected')
    target=db.get(User,data.user_id)
    if not target or target.teach_status!='pending': raise HTTPException(404,'Pending application not found')
    target.teach_status=data.decision
    from app.complete import TeacherProfile
    teacher_profile=db.scalar(select(TeacherProfile).where(TeacherProfile.user_id==target.id))
    if teacher_profile:
        teacher_profile.status=data.decision; teacher_profile.reviewed_at=now(); teacher_profile.rejection_reason=data.reason if data.decision=='rejected' else None
    db.add(AdminLog(admin_id=u.id,action=f'teacher_{data.decision}',target_type='user',target_id=str(target.id)))
    db.add(Notification(user_id=target.id,title='Teacher application update',message=f'Your teacher application was {data.decision}.'+(f' Reason: {data.reason}' if data.reason else '')))
    db.commit(); return {'ok':True,'status':target.teach_status}

# Additional SRS APIs: profile, document verification, notifications, admin and metrics.
@app.get('/api/v1/profile')
def profile(u: User=Depends(current_user)): return {'user':user_out(u)}

@app.patch('/api/v1/profile')
def update_profile(payload: dict, u: User=Depends(current_user), db: Session=Depends(get_db)):
    allowed={'name','phone','college','course','year','interests'}
    for key,value in payload.items():
        if key in allowed:
            if key=='interests': setattr(u,key,__import__('json').dumps(value))
            else: setattr(u,key,str(value)[:500])
    db.commit(); return {'user':user_out(u)}

@app.get('/api/v1/notifications')
def notifications(u: User=Depends(current_user), db: Session=Depends(get_db)):
    rows=db.scalars(select(Notification).where(Notification.user_id==u.id).order_by(Notification.created_at.desc()).limit(100)).all()
    return {'items':[{'id':n.id,'title':n.title,'message':n.message,'is_read':n.is_read,'created_at':n.created_at.isoformat()} for n in rows],'unread':sum(not n.is_read for n in rows)}

@app.post('/api/v1/notifications/{notification_id}/read')
def read_notification(notification_id:int,u:User=Depends(current_user),db:Session=Depends(get_db)):
    n=db.get(Notification,notification_id)
    if not n or n.user_id!=u.id: raise HTTPException(404,'Notification not found')
    n.is_read=True;db.commit();return {'ok':True}

@app.get('/api/v1/admin/overview')
def admin_overview(u:User=Depends(admin_user),db:Session=Depends(get_db)):
    return {'users':db.scalar(select(func.count(User.id))) or 0,'students':db.scalar(select(func.count(User.id)).where(User.role!='admin')) or 0,'pending_teachers':db.scalar(select(func.count(User.id)).where(User.teach_status=='pending')) or 0,'classes':db.scalar(select(func.count(Class.id))) or 0,'enrollments':db.scalar(select(func.count(Enrollment.id))) or 0,'payments':db.scalar(select(func.count(Payment.id))) or 0}

@app.get('/api/v1/admin/users')
def admin_users(q:Optional[str]=None,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    stmt=select(User).order_by(User.created_at.desc())
    if q: stmt=stmt.where(or_(User.name.ilike(f'%{q}%'),User.email.ilike(f'%{q}%')))
    return {'items':[user_out(x) for x in db.scalars(stmt.limit(200)).all()]}

@app.post('/api/v1/admin/users/{user_id}/suspend')
def suspend_user(user_id:int,u:User=Depends(admin_user),db:Session=Depends(get_db)):
    target=db.get(User,user_id)
    if not target: raise HTTPException(404,'User not found')
    if target.id==u.id: raise HTTPException(400,'Cannot suspend your own admin account')
    target.is_active=False;db.add(AdminLog(admin_id=u.id,action='user_suspended',target_type='user',target_id=str(user_id)));db.commit();return {'ok':True}

@app.get('/api/v1/payments/commission-preview')
def commission_preview(amount:Decimal=Query(gt=0),u:User=Depends(current_user),u_db:Session=Depends(get_db)):
    rate,commission,tax,payout=commission_breakdown(amount, u_db)
    from app.complete import CommissionRule
    rule=u_db.get(CommissionRule,1)
    tax_base=rule.tax_base if rule else os.getenv('TAX_ALLOCATION_BASE','gross')
    return {'gross_amount':str(amount),'commission_rate':str(rate),'commission_amount':str(commission),'tax_allocation':str(tax),'teacher_payout':str(payout),'tax_allocation_base':tax_base,'note':'Confirm the tax allocation base with finance before live transactions.'}

# Register extended routers and models before metadata is initialized.
from app import complete as _complete  # noqa: E402,F401

