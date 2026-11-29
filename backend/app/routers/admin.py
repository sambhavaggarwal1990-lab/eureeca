from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.security import utcnow
from app.deps import require_admin
from app.models import (AccountStatus, AdminLog, Class, ClassStatus, ContactSubmission, Enrollment, IssueStatus,
                        LedgerEntryType, Payment, PaymentStatus, PayoutStatus, ReviewStatus, Skill, SkillCategory,
                        SupportIssue, TeacherPayout, TeacherProfile, Transaction, User, VerificationDocument,
                        VerificationStatus, DocPurpose, SkillKind, UserSkill)
from app.routers.verification import doc_to_dict
from app.schemas.classes import CancelIn, ClassUpdate
from app.schemas.common import ShortText, make_page, pagination
from app.services import bookings as booking_svc
from app.services import classes as class_svc
from app.services import payments as pay_svc
from app.services import storage
from app.services.audit import log_admin
from app.services.auth import revoke_all_sessions
from app.services.commission import get_active_config, set_active_config
from app.services.notifications import notify
from app.services.reference import slugify, unique_slug
from app.services.users import user_to_dict

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])
ZERO = Decimal("0.00")


def _page(db: Session, stmt, page: int, page_size: int, mapper, order):
    page, page_size, offset = pagination(page, page_size)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.scalars(stmt.order_by(*order).limit(page_size).offset(offset)).all()
    return make_page([mapper(r) for r in rows], total, page, page_size)


# ---- analytics ---------------------------------------------------------------------------------------
@router.get("/analytics", summary="Platform analytics (all figures are live PostgreSQL aggregates)")
def analytics(db: Session = Depends(get_db)):
    def count(stmt):
        return db.scalar(stmt) or 0

    def ledger(entry):
        return db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(Transaction.entry_type == entry)) or ZERO

    teachers = count(select(func.count()).select_from(TeacherProfile).where(TeacherProfile.status == ReviewStatus.APPROVED))
    top = db.execute(select(Skill.name, func.count(UserSkill.id).label("requests")).join(UserSkill, UserSkill.skill_id == Skill.id)
                     .where(UserSkill.kind == SkillKind.LEARN).group_by(Skill.name)
                     .order_by(func.count(UserSkill.id).desc(), Skill.name).limit(10)).all()
    paid_payouts = db.scalar(select(func.coalesce(func.sum(TeacherPayout.amount), 0)).where(TeacherPayout.status == PayoutStatus.PAID)) or ZERO
    return {
        "users": {"total": count(select(func.count()).select_from(User).where(User.is_admin.is_(False))),
                  "students": count(select(func.count()).select_from(User).where(User.is_admin.is_(False))),
                  "teachers": teachers, "suspended": count(select(func.count()).select_from(User).where(
                      User.account_status == AccountStatus.SUSPENDED))},
        "pending": {"teacher_applications": count(select(func.count()).select_from(TeacherProfile).where(
                        TeacherProfile.status == ReviewStatus.PENDING)),
                    "student_documents": count(select(func.count()).select_from(VerificationDocument).where(
                        VerificationDocument.status == ReviewStatus.PENDING, VerificationDocument.purged_at.is_(None),
                        VerificationDocument.purpose == DocPurpose.STUDENT_VERIFICATION)),
                    "refunds": count(select(func.count()).select_from(Payment).where(Payment.status == PaymentStatus.REFUND_PENDING)),
                    "open_issues": count(select(func.count()).select_from(SupportIssue).where(
                        SupportIssue.status.in_([IssueStatus.OPEN, IssueStatus.IN_REVIEW])))},
        "classes": {"total": count(select(func.count()).select_from(Class)),
                    "published": count(select(func.count()).select_from(Class).where(Class.status == ClassStatus.PUBLISHED))},
        "enrollments": {"total": count(select(func.count()).select_from(Enrollment).where(Enrollment.status == "confirmed"))},
        "transactions": {"count": count(select(func.count()).select_from(Payment).where(Payment.status == PaymentStatus.SUCCEEDED)),
                         "gross_volume": ledger(LedgerEntryType.CHARGE),
                         "commission_collected": ledger(LedgerEntryType.COMMISSION),
                         "tax_allocation": ledger(LedgerEntryType.TAX),
                         "teacher_earnings_accrued": ledger(LedgerEntryType.TEACHER_EARNING),
                         "teacher_payouts_paid": paid_payouts,
                         "teacher_balance_unpaid": ledger(LedgerEntryType.TEACHER_EARNING) - paid_payouts,
                         "mock_payments_included": bool(count(select(func.count()).select_from(Payment).where(Payment.is_mock.is_(True))))},
        "most_requested_skills": [{"skill": n, "requests": c} for n, c in top],
    }


# ---- users ----------------------------------------------------------------------------------------------
@router.get("/users")
def users(q: str | None = None, role: Literal["student", "teacher", "admin"] | None = None,
          account_status: AccountStatus | None = None, page: int = 1, page_size: int = 20, db: Session = Depends(get_db)):
    stmt = select(User)
    if q:
        stmt = stmt.where(User.full_name.ilike(f"%{q}%") | User.email.ilike(f"%{q}%"))
    if account_status:
        stmt = stmt.where(User.account_status == account_status)
    if role == "admin":
        stmt = stmt.where(User.is_admin.is_(True))
    elif role == "teacher":
        stmt = stmt.join(TeacherProfile, TeacherProfile.user_id == User.id).where(TeacherProfile.status == ReviewStatus.APPROVED)
    elif role == "student":
        stmt = stmt.where(User.is_admin.is_(False))
    return _page(db, stmt, page, page_size, user_to_dict, [User.created_at.desc()])


class StatusIn(BaseModel):
    status: Literal["active", "suspended", "deactivated"]
    reason: str | None = Field(default=None, max_length=500)


@router.patch("/users/{user_id}/status", summary="Suspend / reactivate an account")
def set_user_status(user_id: uuid.UUID, data: StatusIn, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    if user.id == admin.id:
        raise Forbidden("You can't change your own account status")
    if data.status != "active" and not data.reason:
        raise Conflict("A reason is required to suspend or deactivate an account")
    user.account_status, user.status_reason = AccountStatus(data.status), data.reason
    if data.status != "active":
        revoke_all_sessions(db, user.id)
    log_admin(db, admin, f"user.{data.status}", "user", user.id, {"reason": data.reason}, request)
    db.commit()
    return user_to_dict(user)


# ---- teacher applications -----------------------------------------------------------------------------------
def _app_row(tp: TeacherProfile) -> dict:
    from app.routers.teachers import application_to_dict
    return {**application_to_dict(tp), "teacher_id": tp.id, "user": {"id": tp.user.id, "name": tp.user.full_name,
            "email": tp.user.email, "college": tp.user.profile.college}}


@router.get("/teacher-applications")
def applications(status: ReviewStatus | None = ReviewStatus.PENDING, page: int = 1, page_size: int = 20,
                 db: Session = Depends(get_db)):
    stmt = select(TeacherProfile)
    if status:
        stmt = stmt.where(TeacherProfile.status == status)
    return _page(db, stmt, page, page_size, _app_row, [TeacherProfile.applied_at])


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    reason: ShortText | None = None


@router.post("/teacher-applications/{teacher_id}/decision")
def decide_application(teacher_id: uuid.UUID, data: DecisionIn, request: Request, admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    tp = db.scalar(select(TeacherProfile).where(TeacherProfile.id == teacher_id).with_for_update())
    if not tp:
        raise NotFound("Application not found")
    if tp.status != ReviewStatus.PENDING:
        raise Conflict(f"This application was already {tp.status.value}")
    if data.decision == "reject" and not data.reason:
        raise Conflict("A rejection reason is required")
    approve = data.decision == "approve"
    tp.status = ReviewStatus.APPROVED if approve else ReviewStatus.REJECTED
    tp.rejection_reason = None if approve else data.reason
    tp.reviewed_at, tp.reviewed_by_id = utcnow(), admin.id
    notify(db, tp.user, "teacher_application_decision",
           "Your teacher application was approved" if approve else "Your teacher application was not approved",
           "Congratulations! You can now create and publish classes from your dashboard." if approve else
           f"Unfortunately we couldn't approve your application. Reason: {data.reason}. You may re-apply.", "/dashboard")
    log_admin(db, admin, f"teacher_application.{data.decision}", "teacher_profile", tp.id, {"reason": data.reason}, request)
    db.commit()
    return _app_row(tp)


# ---- verification documents -------------------------------------------------------------------------------------
def _doc_row(d: VerificationDocument) -> dict:
    return {**doc_to_dict(d), "user_id": d.user_id}


@router.get("/verification/documents")
def documents(status: ReviewStatus | None = ReviewStatus.PENDING, page: int = 1, page_size: int = 20,
              db: Session = Depends(get_db)):
    stmt = select(VerificationDocument)
    if status:
        stmt = stmt.where(VerificationDocument.status == status)

    def mapper(d):
        u = db.get(User, d.user_id)
        return {**_doc_row(d), "user": {"id": u.id, "name": u.full_name, "email": u.email,
                                        "college": u.profile.college if u.profile else None}}
    return _page(db, stmt, page, page_size, mapper, [VerificationDocument.created_at])


@router.get("/verification/documents/{doc_id}/file", summary="Stream a private document (admin only, audited)")
def document_file(doc_id: uuid.UUID, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    doc = db.get(VerificationDocument, doc_id)
    if not doc:
        raise NotFound("Document not found")
    if not doc.storage_key:
        raise Conflict("This document was deleted after verification (retention policy)", code="document_purged")
    path = storage.resolve(doc.storage_key)
    if not path.exists():
        raise NotFound("The stored file is missing")
    log_admin(db, admin, "document.view", "verification_document", doc.id, {"user_id": str(doc.user_id)}, request)
    db.commit()
    return FileResponse(path, media_type=doc.content_type, filename=doc.original_filename,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                        content_disposition_type="inline")


@router.post("/verification/documents/{doc_id}/decision")
def decide_document(doc_id: uuid.UUID, data: DecisionIn, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    doc = db.scalar(select(VerificationDocument).where(VerificationDocument.id == doc_id).with_for_update())
    if not doc:
        raise NotFound("Document not found")
    if doc.status != ReviewStatus.PENDING:
        raise Conflict(f"This document was already {doc.status.value}")
    if data.decision == "reject" and not data.reason:
        raise Conflict("A rejection reason is required")
    approve = data.decision == "approve"
    doc.status = ReviewStatus.APPROVED if approve else ReviewStatus.REJECTED
    doc.rejection_reason = None if approve else data.reason
    doc.reviewed_at, doc.reviewed_by_id = utcnow(), admin.id
    user = db.get(User, doc.user_id)
    if doc.purpose == DocPurpose.STUDENT_VERIFICATION:
        user.verification_status = VerificationStatus.APPROVED if approve else VerificationStatus.REJECTED
        user.verification_reason = None if approve else data.reason
        notify(db, user, "verification_update", "You're verified!" if approve else "Verification needs attention",
               "Your student verification is approved. You can now book classes." if approve else
               f"We couldn't verify your document: {data.reason}. Please upload a clearer fee slip or ID card.", "/dashboard")
    if settings.DELETE_DOCS_AFTER_VERIFICATION:  # retention policy (configurable until confirmed)
        storage.delete(doc.storage_key)
        doc.storage_key, doc.purged_at = None, utcnow()
    log_admin(db, admin, f"document.{data.decision}", "verification_document", doc.id,
              {"user_id": str(doc.user_id), "reason": data.reason, "file_deleted": doc.purged_at is not None}, request)
    db.commit()
    return _doc_row(doc)


# ---- classes ---------------------------------------------------------------------------------------------------------
@router.get("/classes")
def classes(status: ClassStatus | None = None, q: str | None = None, page: int = 1, page_size: int = 20,
            db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size)
    stmt = class_svc.class_select()
    if status:
        stmt = stmt.where(Class.status == status)
    if q:
        stmt = stmt.where(Class.title.ilike(f"%{q}%") | User.full_name.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.execute(stmt.order_by(Class.created_at.desc()).limit(page_size).offset(offset)).all()
    return make_page([class_svc.row_to_dict(r, include_private=True) for r in rows], total, page, page_size)


@router.patch("/classes/{class_id}")
def edit_class(class_id: uuid.UUID, data: ClassUpdate, request: Request, admin: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    cls = db.get(Class, class_id)
    if not cls:
        raise NotFound("Class not found")
    class_svc.apply_update(db, cls, data)
    log_admin(db, admin, "class.edit", "class", cls.id, data.model_dump(exclude_unset=True, mode="json"), request)
    db.commit()
    return class_svc.class_detail(db, cls.id, admin)


@router.post("/classes/{class_id}/unpublish")
def admin_unpublish(class_id: uuid.UUID, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    cls = db.get(Class, class_id)
    if not cls:
        raise NotFound("Class not found")
    class_svc.unpublish_class(db, cls)
    log_admin(db, admin, "class.unpublish", "class", cls.id, {}, request)
    db.commit()
    return class_svc.class_detail(db, cls.id, admin)


@router.post("/classes/{class_id}/cancel", summary="Remove a class: students are refunded and notified")
def admin_cancel(class_id: uuid.UUID, data: CancelIn, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    cls = db.get(Class, class_id)
    if not cls:
        raise NotFound("Class not found")
    booking_svc.cancel_class(db, cls, data.reason, by="admin")
    log_admin(db, admin, "class.cancel", "class", cls.id, {"reason": data.reason}, request)
    db.commit()
    return class_svc.class_detail(db, cls.id, admin)


# ---- categories & skills ------------------------------------------------------------------------------------------------
class CategoryIn(BaseModel):
    name: ShortText
    description: str | None = Field(default=None, max_length=300)
    sort_order: int = 0
    is_active: bool = True


class SkillIn(BaseModel):
    name: ShortText
    category_id: uuid.UUID
    is_active: bool = True


def _cat(c: SkillCategory) -> dict:
    return {"id": c.id, "name": c.name, "slug": c.slug, "description": c.description, "sort_order": c.sort_order,
            "is_active": c.is_active, "skills": [{"id": s.id, "name": s.name, "is_active": s.is_active,
                                                  "is_user_submitted": s.is_user_submitted} for s in c.skills]}


@router.get("/categories")
def admin_categories(db: Session = Depends(get_db)):
    return [_cat(c) for c in db.scalars(select(SkillCategory).order_by(SkillCategory.sort_order, SkillCategory.name))]


@router.post("/categories", status_code=201)
def create_category(data: CategoryIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.scalar(select(SkillCategory.id).where(func.lower(SkillCategory.name) == data.name.lower())):
        raise Conflict("A category with this name already exists")
    c = SkillCategory(name=data.name, slug=unique_slug(db, SkillCategory, data.name), description=data.description,
                      sort_order=data.sort_order, is_active=data.is_active)
    db.add(c)
    db.flush()
    log_admin(db, admin, "category.create", "skill_category", c.id, {"name": c.name}, request)
    db.commit()
    return _cat(c)


@router.patch("/categories/{category_id}")
def update_category(category_id: uuid.UUID, data: CategoryIn, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    c = db.get(SkillCategory, category_id)
    if not c:
        raise NotFound("Category not found")
    clash = db.scalar(select(SkillCategory.id).where(func.lower(SkillCategory.name) == data.name.lower(), SkillCategory.id != c.id))
    if clash:
        raise Conflict("A category with this name already exists")
    c.name, c.description, c.sort_order, c.is_active = data.name, data.description, data.sort_order, data.is_active
    log_admin(db, admin, "category.update", "skill_category", c.id, data.model_dump(), request)
    db.commit()
    return _cat(c)


@router.delete("/categories/{category_id}")
def delete_category(category_id: uuid.UUID, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = db.get(SkillCategory, category_id)
    if not c:
        raise NotFound("Category not found")
    if c.skills:
        raise Conflict("Move or delete this category's skills first (or deactivate the category)")
    db.delete(c)
    log_admin(db, admin, "category.delete", "skill_category", category_id, {"name": c.name}, request)
    db.commit()
    return {"message": "Category deleted"}


@router.post("/skills", status_code=201)
def create_skill(data: SkillIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if not db.get(SkillCategory, data.category_id):
        raise NotFound("Category not found")
    if db.scalar(select(Skill.id).where(func.lower(Skill.name) == data.name.lower())):
        raise Conflict("A skill with this name already exists")
    s = Skill(category_id=data.category_id, name=data.name, slug=unique_slug(db, Skill, data.name), is_active=data.is_active)
    db.add(s)
    db.flush()
    log_admin(db, admin, "skill.create", "skill", s.id, {"name": s.name}, request)
    db.commit()
    return {"id": s.id, "name": s.name, "category_id": s.category_id, "is_active": s.is_active}


@router.patch("/skills/{skill_id}")
def update_skill(skill_id: uuid.UUID, data: SkillIn, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    s = db.get(Skill, skill_id)
    if not s:
        raise NotFound("Skill not found")
    if db.scalar(select(Skill.id).where(func.lower(Skill.name) == data.name.lower(), Skill.id != s.id)):
        raise Conflict("A skill with this name already exists")
    s.name, s.category_id, s.is_active, s.is_user_submitted = data.name, data.category_id, data.is_active, False
    log_admin(db, admin, "skill.update", "skill", s.id, {"name": s.name, "active": s.is_active}, request)
    db.commit()
    return {"id": s.id, "name": s.name, "category_id": s.category_id, "is_active": s.is_active}


# ---- payments, ledger, commission, payouts ----------------------------------------------------------------------------------------
@router.get("/payments")
def payments(status: PaymentStatus | None = None, page: int = 1, page_size: int = 20, db: Session = Depends(get_db)):
    stmt = select(Payment)
    if status:
        stmt = stmt.where(Payment.status == status)

    def mapper(p):
        d = pay_svc.payment_to_dict(db, p, admin=True)
        d["student"] = db.get(User, p.student_id).full_name
        return d
    return _page(db, stmt, page, page_size, mapper, [Payment.created_at.desc()])


@router.get("/transactions", summary="Append-only ledger")
def transactions(entry_type: LedgerEntryType | None = None, page: int = 1, page_size: int = 50, db: Session = Depends(get_db)):
    stmt = select(Transaction)
    if entry_type:
        stmt = stmt.where(Transaction.entry_type == entry_type)
    return _page(db, stmt, page, page_size, lambda t: {
        "id": t.id, "payment_id": t.payment_id, "teacher_id": t.teacher_id, "entry_type": t.entry_type.value,
        "kind": t.kind.value, "amount": t.amount, "currency": t.currency, "payout_id": t.payout_id,
        "created_at": t.created_at}, [Transaction.created_at.desc(), Transaction.id])


class RefundIn(BaseModel):
    reference: str | None = Field(default=None, max_length=100, description="Manual refund reference if not refunded via the gateway")


@router.post("/payments/{payment_id}/refund", summary="Complete a queued refund")
def refund(payment_id: uuid.UUID, data: RefundIn, request: Request, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)):
    p = db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
    if not p:
        raise NotFound("Payment not found")
    pay_svc.complete_refund(db, p, data.reference)
    log_admin(db, admin, "payment.refund", "payment", p.id, {"reference": p.refund_reference}, request)
    db.commit()
    return pay_svc.payment_to_dict(db, p, admin=True)


class CommissionIn(BaseModel):
    threshold_amount: Decimal = Field(ge=0)
    rate_low_percent: Decimal = Field(ge=0, le=100)
    rate_high_percent: Decimal = Field(ge=0, le=100)
    tax_rate_percent: Decimal = Field(ge=0, le=100)
    tax_basis: Literal["gross", "commission"]
    tax_deducted_from_teacher: bool = True
    note: str | None = Field(default=None, max_length=300)


def _cfg(c) -> dict:
    return {"id": c.id, "threshold_amount": c.threshold_amount, "rate_low_percent": c.rate_low_percent,
            "rate_high_percent": c.rate_high_percent, "tax_rate_percent": c.tax_rate_percent,
            "tax_basis": c.tax_basis, "tax_deducted_from_teacher": c.tax_deducted_from_teacher, "note": c.note,
            "created_at": c.created_at}


@router.get("/commission")
def get_commission(db: Session = Depends(get_db)):
    row = get_active_config(db)
    db.commit()
    return _cfg(row)


@router.put("/commission", summary="Change commission rules (applies to FUTURE payments only)")
def put_commission(data: CommissionIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = set_active_config(db, admin_id=admin.id, threshold=data.threshold_amount, rate_low=data.rate_low_percent,
                            rate_high=data.rate_high_percent, tax_rate=data.tax_rate_percent, tax_basis=data.tax_basis,
                            tax_deducted_from_teacher=data.tax_deducted_from_teacher, note=data.note)
    log_admin(db, admin, "commission.update", "commission_config", row.id, data.model_dump(mode="json"), request)
    db.commit()
    return _cfg(row)


def _payout(p: TeacherPayout) -> dict:
    return {"id": p.id, "teacher_id": p.teacher_id, "teacher": p.teacher.user.full_name, "amount": p.amount,
            "currency": p.currency, "status": p.status.value, "reference": p.reference, "notes": p.notes,
            "created_at": p.created_at, "paid_at": p.paid_at}


@router.get("/payouts/balances", summary="Unpaid balance per teacher")
def balances(db: Session = Depends(get_db)):
    cutoff = utcnow() - dt.timedelta(days=settings.PAYOUT_HOLD_DAYS)
    rows = db.execute(select(Transaction.teacher_id, func.sum(Transaction.amount)).where(
        Transaction.entry_type == LedgerEntryType.TEACHER_EARNING, Transaction.payout_id.is_(None),
        Transaction.teacher_id.is_not(None), Transaction.created_at <= cutoff).group_by(Transaction.teacher_id)
        .having(func.sum(Transaction.amount) > 0)).all()
    out = []
    for tid, amount in rows:
        tp = db.get(TeacherProfile, tid)
        out.append({"teacher_id": tid, "teacher": tp.user.full_name, "email": tp.user.email, "unpaid": amount})
    return sorted(out, key=lambda r: -r["unpaid"])


@router.get("/payouts")
def payouts(status: PayoutStatus | None = None, page: int = 1, page_size: int = 20, db: Session = Depends(get_db)):
    stmt = select(TeacherPayout)
    if status:
        stmt = stmt.where(TeacherPayout.status == status)
    return _page(db, stmt, page, page_size, _payout, [TeacherPayout.created_at.desc()])


class PayoutCreate(BaseModel):
    teacher_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=500)


@router.post("/payouts", status_code=201, summary="Batch a teacher's unpaid earnings into a payout")
def create_payout(data: PayoutCreate, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    tp = db.get(TeacherProfile, data.teacher_id)
    if not tp:
        raise NotFound("Teacher not found")
    cutoff = utcnow() - dt.timedelta(days=settings.PAYOUT_HOLD_DAYS)
    entries = db.scalars(select(Transaction).where(
        Transaction.teacher_id == tp.id, Transaction.entry_type == LedgerEntryType.TEACHER_EARNING,
        Transaction.payout_id.is_(None), Transaction.created_at <= cutoff).with_for_update()).all()
    amount = sum((e.amount for e in entries), ZERO)
    if amount <= 0:
        raise Conflict("There is nothing to pay out for this teacher", code="nothing_to_pay")
    payout = TeacherPayout(teacher_id=tp.id, amount=amount, status=PayoutStatus.PENDING, created_by_id=admin.id, notes=data.notes)
    db.add(payout)
    db.flush()
    for e in entries:
        e.payout_id = payout.id
    log_admin(db, admin, "payout.create", "teacher_payout", payout.id, {"amount": str(amount), "teacher_id": str(tp.id)}, request)
    notify(db, tp.user, "payout_update", "Payout initiated", f"A payout of ₹{amount} has been initiated.", "/dashboard")
    db.commit()
    return _payout(payout)


class PayoutDone(BaseModel):
    reference: str = Field(min_length=3, max_length=120)


class PayoutFail(BaseModel):
    reason: ShortText


@router.post("/payouts/{payout_id}/mark-paid")
def mark_paid(payout_id: uuid.UUID, data: PayoutDone, request: Request, admin: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    p = db.scalar(select(TeacherPayout).where(TeacherPayout.id == payout_id).with_for_update())
    if not p:
        raise NotFound("Payout not found")
    if p.status != PayoutStatus.PENDING:
        raise Conflict(f"This payout is already {p.status.value}")
    p.status, p.reference, p.paid_at = PayoutStatus.PAID, data.reference, utcnow()
    notify(db, p.teacher.user, "payout_update", "Payout sent", f"₹{p.amount} was paid out (ref {data.reference}).", "/dashboard")
    log_admin(db, admin, "payout.paid", "teacher_payout", p.id, {"reference": data.reference}, request)
    db.commit()
    return _payout(p)


@router.post("/payouts/{payout_id}/mark-failed", summary="Mark failed and release the earnings for the next payout")
def mark_failed(payout_id: uuid.UUID, data: PayoutFail, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    p = db.scalar(select(TeacherPayout).where(TeacherPayout.id == payout_id).with_for_update())
    if not p:
        raise NotFound("Payout not found")
    if p.status != PayoutStatus.PENDING:
        raise Conflict(f"This payout is already {p.status.value}")
    p.status, p.notes = PayoutStatus.FAILED, data.reason
    for e in db.scalars(select(Transaction).where(Transaction.payout_id == p.id)):
        e.payout_id = None
    notify(db, p.teacher.user, "payout_update", "Payout failed", f"Your payout couldn't be completed: {data.reason}. "
           "It will be retried.", "/dashboard")
    log_admin(db, admin, "payout.failed", "teacher_payout", p.id, {"reason": data.reason}, request)
    db.commit()
    return _payout(p)


# ---- issues, logs, submissions ------------------------------------------------------------------------------------------------------------------
class IssueUpdate(BaseModel):
    status: IssueStatus
    resolution: str | None = Field(default=None, max_length=2000)


@router.get("/issues")
def issues(status: IssueStatus | None = None, page: int = 1, page_size: int = 20, db: Session = Depends(get_db)):
    stmt = select(SupportIssue)
    if status:
        stmt = stmt.where(SupportIssue.status == status)
    return _page(db, stmt, page, page_size, lambda i: {
        "id": i.id, "category": i.category, "subject": i.subject, "description": i.description, "status": i.status.value,
        "target_type": i.target_type, "target_id": i.target_id, "resolution": i.resolution, "created_at": i.created_at,
        "reporter": {"id": i.reporter_id, "name": db.get(User, i.reporter_id).full_name,
                     "email": db.get(User, i.reporter_id).email}}, [SupportIssue.created_at.desc()])


@router.patch("/issues/{issue_id}")
def update_issue(issue_id: uuid.UUID, data: IssueUpdate, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    i = db.get(SupportIssue, issue_id)
    if not i:
        raise NotFound("Issue not found")
    i.status, i.resolution = data.status, data.resolution
    if data.status in (IssueStatus.RESOLVED, IssueStatus.DISMISSED):
        i.resolved_by_id, i.resolved_at = admin.id, utcnow()
        notify(db, db.get(User, i.reporter_id), "issue_update", "Your report was reviewed",
               f"“{i.subject}” is now {data.status.value}." + (f" {data.resolution}" if data.resolution else ""), "/dashboard")
    log_admin(db, admin, "issue.update", "support_issue", i.id, {"status": data.status.value}, request)
    db.commit()
    return {"id": i.id, "status": i.status.value, "resolution": i.resolution}


@router.get("/logs", summary="Admin audit log")
def logs(action: str | None = None, page: int = 1, page_size: int = 50, db: Session = Depends(get_db)):
    stmt = select(AdminLog)
    if action:
        stmt = stmt.where(AdminLog.action.ilike(f"{action}%"))
    return _page(db, stmt, page, page_size, lambda l: {
        "id": l.id, "admin_id": l.admin_id, "action": l.action, "entity_type": l.entity_type, "entity_id": l.entity_id,
        "details": l.details, "ip_address": l.ip_address, "created_at": l.created_at}, [AdminLog.created_at.desc()])


@router.get("/contact-submissions")
def submissions(kind: Literal["contact", "interest"] | None = None, page: int = 1, page_size: int = 50,
                db: Session = Depends(get_db)):
    stmt = select(ContactSubmission)
    if kind:
        stmt = stmt.where(ContactSubmission.kind == kind)
    return _page(db, stmt, page, page_size, lambda c: {
        "id": c.id, "kind": c.kind, "name": c.name, "email": c.email, "phone": c.phone, "college": c.college,
        "subject": c.subject, "message": c.message, "skills": c.skills, "role_interest": c.role_interest,
        "created_at": c.created_at}, [ContactSubmission.created_at.desc()])
