"""Tenant resolution. Non-members get 404, never 403, and never data."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal, current_principal
from app.db import DbScope, new_session
from app.models import Tenant, TenantMember
from app.permissions import ALL_TENANT_ROLES, PREPARER_EDIT_PLAN_ROLES, Action

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


@dataclass
class TenantContext:
    db: Session
    principal: Principal
    tenant: Tenant
    plan_role: str | None  # None for Admin/Partner without explicit membership
    ip: str

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id

    def can(self, action: Action) -> bool:
        if not self.principal.can(action):
            return False
        if action == Action.EDIT_PLAN_DATA and self.principal.roles <= {"Preparer", "Viewer"}:
            return self.plan_role in PREPARER_EDIT_PLAN_ROLES
        return True

    def require(self, action: Action) -> None:
        if not self.can(action):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this")

    def audit(
        self,
        action: str,
        object_type: str,
        object_id: object = "",
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        audit.record(
            self.db,
            tenant_id=self.tenant.id,
            user_oid=self.principal.oid,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            before=before,
            after=after,
            ip=self.ip,
        )


def principal_scope(p: Principal, tenant_id: str = "") -> DbScope:
    return DbScope(
        tenant_id=tenant_id,
        user_oid=p.oid,
        user_email=p.email,
        all_tenants=bool(p.roles & ALL_TENANT_ROLES),
    )


def firm_session(p: Principal = Depends(current_principal)) -> Iterator[Session]:
    s = new_session(principal_scope(p))
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def tenant_context(
    tenant_id: str, request: Request, p: Principal = Depends(current_principal)
) -> Iterator[TenantContext]:
    try:
        tid = uuid.UUID(tenant_id)
    except ValueError as e:
        raise NOT_FOUND from e
    # Membership check runs before the tenant scope is set: scope carries only the user.
    s = new_session(principal_scope(p))
    try:
        member = s.scalars(
            select(TenantMember).where(
                TenantMember.tenant_id == tid,
                or_(TenantMember.user_oid == p.oid, TenantMember.email == p.email),
            )
        ).first()
        is_firmwide = bool(p.roles & ALL_TENANT_ROLES)
        if member is None and not is_firmwide:
            raise NOT_FOUND
        if not p.roles:
            raise NOT_FOUND
        if member is not None and member.user_oid is None:
            member.user_oid = p.oid  # bind email-invited membership to the Entra object id
        s.commit()
        s.info["scope"] = principal_scope(p, str(tid))
        tenant = s.get(Tenant, tid)
        if tenant is None:
            raise NOT_FOUND
        ip = request.client.host if request.client else ""
        yield TenantContext(
            db=s, principal=p, tenant=tenant, plan_role=member.plan_role if member else None, ip=ip
        )
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
