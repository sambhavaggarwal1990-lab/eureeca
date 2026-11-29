from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFound
from app.core.security import utcnow
from app.deps import current_user
from app.models import Notification, User
from app.schemas.common import make_page, pagination
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


def to_dict(n: Notification) -> dict:
    return {"id": n.id, "type": n.type, "title": n.title, "body": n.body, "link": n.link, "is_read": n.is_read,
            "created_at": n.created_at}


@router.get("")
def list_notifications(unread_only: bool = False, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    page, page_size, offset = pagination(page, page_size)
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(page_size).offset(offset)).all()
    page_obj = make_page([to_dict(n) for n in rows], total, page, page_size)
    page_obj["unread_count"] = svc.unread_count(db, user.id)
    return page_obj


@router.get("/unread-count")
def unread(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread_count": svc.unread_count(db, user.id)}


@router.post("/read-all")
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"updated": svc.mark_all_read(db, user.id), "unread_count": 0}


@router.post("/{notification_id}/read")
def read_one(notification_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise NotFound("Notification not found")
    if not n.is_read:
        n.is_read, n.read_at = True, utcnow()
        db.commit()
    return {**to_dict(n), "unread_count": svc.unread_count(db, user.id)}
