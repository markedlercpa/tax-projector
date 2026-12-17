"""Append-only audit trail."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent

SENSITIVE = {"refresh_token", "refresh_token_enc", "ein", "ein_enc", "ssn", "ssn_enc", "pdf"}


def _clean(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: ("[redacted]" if k in SENSITIVE else _clean(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, (Decimal, uuid.UUID)):
        return str(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def record(
    db: Session,
    *,
    tenant_id: uuid.UUID | None,
    user_oid: str,
    action: str,
    object_type: str,
    object_id: str | uuid.UUID = "",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str = "",
) -> None:
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            user_oid=user_oid,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            before=_clean(before) if before is not None else None,
            after=_clean(after) if after is not None else None,
            ip=ip,
        )
    )
