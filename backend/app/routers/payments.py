from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.deps import current_user
from app.models import Payment, User
from app.routers.bookings import booking_to_dict
from app.schemas.common import make_page, pagination
from app.services import bookings as booking_svc
from app.services import payments as svc

router = APIRouter(prefix="/payments", tags=["payments"])


class OrderIn(BaseModel):
    enrollment_id: uuid.UUID


class VerifyIn(BaseModel):
    provider_payment_id: str = Field(min_length=3, max_length=100)
    signature: str = Field(min_length=10, max_length=200)


class SimulateIn(BaseModel):
    outcome: Literal["success", "failed", "pending"]
    event_id: str | None = Field(default=None, max_length=100,
                                 description="Re-using an event_id replays the same webhook (tests idempotency)")


@router.post("/orders", summary="Create / resume the payment order for a pending booking (use to retry a failed payment)")
def create_order(data: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    enr = booking_svc.get_owned_enrollment(db, user, data.enrollment_id)
    payment = svc.create_attempt(db, enr)
    return {"payment": svc.payment_to_dict(db, payment), "checkout": svc.checkout_data(payment)}


@router.post("/{payment_id}/verify", summary="Checkout callback: confirms a payment ONLY if the gateway signature is valid")
def verify(payment_id: uuid.UUID, data: VerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    payment = svc.verify_client_payment(db, user, payment_id, data.provider_payment_id, data.signature)
    enr = booking_svc.get_owned_enrollment(db, user, payment.enrollment_id)
    return {"payment": svc.payment_to_dict(db, payment), "booking": booking_to_dict(db, enr)}


@router.post("/{payment_id}/mock/simulate",
             summary="DEV ONLY (PAYMENT_PROVIDER=mock): simulate the gateway sending a signed webhook")
def mock_simulate(payment_id: uuid.UUID, data: SimulateIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    result = svc.simulate_mock(db, user, payment_id, data.outcome, data.event_id)
    payment = svc.get_owned_payment(db, user, payment_id)
    db.refresh(payment)
    enr = booking_svc.get_owned_enrollment(db, user, payment.enrollment_id)
    db.refresh(enr)
    return {**result, "payment": svc.payment_to_dict(db, payment), "booking": booking_to_dict(db, enr, with_checkout=True)}


@router.post("/webhook/{provider}", summary="Gateway webhook (signature-verified, idempotent)", include_in_schema=True)
async def webhook(provider: str, request: Request, db: Session = Depends(get_db)):
    body = await request.body()
    return svc.process_webhook(db, provider, body, dict(request.headers))


@router.get("", summary="My payment history")
def history(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size)
    stmt = select(Payment).where(Payment.student_id == user.id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Payment.created_at.desc()).limit(page_size).offset(offset)).all()
    return make_page([svc.payment_to_dict(db, p) for p in rows], total, page, page_size)


@router.get("/{payment_id}")
def get_payment(payment_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.payment_to_dict(db, svc.get_owned_payment(db, user, payment_id))
