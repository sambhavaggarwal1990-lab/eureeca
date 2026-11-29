from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.ratelimit import client_ip, rate_limit
from app.deps import current_user
from app.models import ContactSubmission, SupportIssue, User
from app.schemas.common import Language, LongText, Name, Phone, ShortText, SkillName, Txt, _dedupe_ci
from app.services.notifications import notify

router = APIRouter(prefix="/contact", tags=["contact"])
_limit = Depends(rate_limit("public-form", "PUBLIC_FORM_RATE_LIMIT_PER_MINUTE"))


class ContactIn(BaseModel):
    name: Name
    email: EmailStr
    subject: ShortText | None = None
    message: Txt(10, 3000)


class InterestIn(BaseModel):
    """Pre-launch interest form."""
    name: Name
    email: EmailStr
    phone: Phone | None = None
    college: ShortText | None = None
    course_year: ShortText | None = None
    role_interest: Literal["learn", "teach", "both"] = "learn"
    skills: list[SkillName] = Field(default_factory=list, max_length=5)
    languages: list[Language] = Field(default_factory=list, max_length=5)
    message: LongText | None = Field(default=None, max_length=1000)

    @field_validator("skills", "languages")
    @classmethod
    def _d(cls, v):
        return _dedupe_ci(v)


class IssueIn(BaseModel):
    category: Literal["class", "user", "payment", "technical", "other"]
    subject: Txt(3, 200)
    description: Txt(10, 5000)
    target_type: Literal["class", "user", "payment", "enrollment"] | None = None
    target_id: str | None = Field(default=None, max_length=64)


def _store(db: Session, request: Request, kind: str, data: dict) -> ContactSubmission:
    row = ContactSubmission(kind=kind, ip_address=client_ip(request), **data)
    db.add(row)
    db.commit()
    return row


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[_limit], summary="Contact form")
def contact(data: ContactIn, request: Request, db: Session = Depends(get_db)):
    row = _store(db, request, "contact", {**data.model_dump(), "email": str(data.email).lower()})
    _confirm(db, row, "We received your message",
             "Thanks for contacting EURECAA. We'll get back to you soon.")
    return {"id": row.id, "message": "Thanks! We'll get back to you soon."}


@router.post("/interest", status_code=status.HTTP_201_CREATED, dependencies=[_limit], summary="Pre-launch interest form")
def interest(data: InterestIn, request: Request, db: Session = Depends(get_db)):
    row = _store(db, request, "interest", {**data.model_dump(), "email": str(data.email).lower()})
    _confirm(db, row, "You're on the EURECAA list", "Thanks for your interest! We'll email you when we launch.")
    return {"id": row.id, "message": "You're on the list!"}


def _confirm(db: Session, row: ContactSubmission, subject: str, body: str) -> None:
    """Confirmation email (sent straight away; failures are logged, never surfaced)."""
    from app.integrations.email import EmailError, send_email
    try:
        send_email(row.email, subject, f"Hi {row.name.split()[0]},\n\n{body}\n\n— Team EURECAA")
    except EmailError:
        pass


@router.post("/report", status_code=status.HTTP_201_CREATED, summary="Report an issue (signed-in users)")
def report(data: IssueIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    issue = SupportIssue(reporter_id=user.id, **data.model_dump())
    db.add(issue)
    notify(db, user, "issue_received", "We received your report", f"Thanks, we're looking into “{data.subject}”.",
           "/dashboard", email=False)
    db.commit()
    return {"id": issue.id, "status": issue.status.value}
