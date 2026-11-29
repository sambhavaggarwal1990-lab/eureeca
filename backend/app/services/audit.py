from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.ratelimit import client_ip
from app.models import AdminLog, User


def log_admin(db: Session, admin: User, action: str, entity_type: str, entity_id, details: dict | None = None,
              request: Request | None = None) -> AdminLog:
    """Append to the admin audit log (SRS section 8). Caller commits."""
    entry = AdminLog(admin_id=admin.id, action=action, entity_type=entity_type,
                     entity_id=str(entity_id) if entity_id is not None else None,
                     details=details or {}, ip_address=client_ip(request) if request else None)
    db.add(entry)
    return entry
