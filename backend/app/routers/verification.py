from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import Conflict, Forbidden
from app.deps import current_user
from app.models import (DocPurpose, DocType, ReviewStatus, User, VerificationDocument, VerificationMethod,
                        VerificationStatus)
from app.services import storage
from app.services.auth import is_college_email
from app.services.notifications import notify

router = APIRouter(prefix="/verification", tags=["verification"])


def doc_to_dict(d: VerificationDocument) -> dict:
    """Metadata only: no storage key, no URL. Files are never publicly addressable."""
    return {"id": d.id, "purpose": d.purpose.value, "doc_type": d.doc_type.value, "filename": d.original_filename,
            "size_bytes": d.size_bytes, "status": d.status.value, "rejection_reason": d.rejection_reason,
            "created_at": d.created_at, "reviewed_at": d.reviewed_at, "file_deleted": d.purged_at is not None}


@router.get("/status")
def verification_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    docs = db.scalars(select(VerificationDocument).where(VerificationDocument.user_id == user.id)
                      .order_by(VerificationDocument.created_at.desc())).all()
    return {"email_verified": user.email_verified,
            "method": user.verification_method.value if user.verification_method else None,
            "status": user.verification_status.value, "reason": user.verification_reason,
            "college_email": is_college_email(user.email),
            "documents": [doc_to_dict(d) for d in docs]}


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    doc_type: Literal["fee_slip", "id_card", "faculty_id", "supporting"] = Form(...),
    purpose: Literal["student_verification", "teacher_application"] = Form("student_verification"),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Upload a fee slip / ID card (or teacher supporting document) to PRIVATE storage."""
    if purpose == "student_verification":
        if user.verification_status == VerificationStatus.APPROVED:
            raise Conflict("You are already verified")
        if doc_type not in ("fee_slip", "id_card"):
            raise Conflict("Student verification needs a college fee slip or ID card")
    else:
        if not user.teacher_profile or user.teacher_profile.status != ReviewStatus.PENDING:
            raise Forbidden("Submit a teacher application first")
    stored = await storage.save_upload(file, subdir=f"verification/{user.id}", allowed=storage.DOC_TYPES)
    doc = VerificationDocument(user_id=user.id, purpose=DocPurpose(purpose), doc_type=DocType(doc_type),
                               storage_key=stored.key, original_filename=stored.filename, content_type=stored.content_type,
                               size_bytes=stored.size, sha256=stored.sha256)
    db.add(doc)
    if purpose == "student_verification":
        user.verification_status, user.verification_reason = VerificationStatus.PENDING, None
        user.verification_method = VerificationMethod.DOCUMENT
        notify(db, user, "verification_update", "Document received",
               "We received your document. An administrator will review it shortly.", "/dashboard")
    db.commit()
    return doc_to_dict(doc)


@router.get("/documents")
def list_my_documents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    docs = db.scalars(select(VerificationDocument).where(VerificationDocument.user_id == user.id)
                      .order_by(VerificationDocument.created_at.desc())).all()
    return [doc_to_dict(d) for d in docs]
