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
from app.models import Tenant, TenantLink, TenantMember
from app.permissions import (
    ALL_TENANT_ROLES,
    CLIENT_ROLE,
    FIRM_ONLY_ACTIONS,
    Action,
    best_role,
    record_allows,
)

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


@dataclass
class TenantContext:
    db: Session
    principal: Principal
    tenant: Tenant
    plan_role: str | None  # None for Admin/Partner without explicit membership
    ip: str
    read_ids: tuple[uuid.UUID, ...] = ()
    write_ids: tuple[uuid.UUID, ...] = ()

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id

    @property
    def kind(self) -> str:
        return self.tenant.kind

    def readable(self, tenant_id: uuid.UUID | None) -> bool:
        return tenant_id == self.tenant.id or tenant_id in self.read_ids

    def writable(self, tenant_id: uuid.UUID | None) -> bool:
        return tenant_id == self.tenant.id or tenant_id in self.write_ids

    def can(self, action: Action) -> bool:
        if not self.principal.can(action):
            return False
        if action in FIRM_ONLY_ACTIONS or self.principal.roles & ALL_TENANT_ROLES:
            return True
        return self.plan_role is not None and record_allows(self.plan_role, action)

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


def principal_scope(
    p: Principal,
    tenant_id: str = "",
    read: tuple[uuid.UUID, ...] = (),
    write: tuple[uuid.UUID, ...] = (),
) -> DbScope:
    return DbScope(
        tenant_id=tenant_id,
        user_oid=p.oid,
        user_email=p.email,
        all_tenants=bool(p.roles & ALL_TENANT_ROLES),
        read_tenants=tuple(str(x) for x in read),
        write_tenants=tuple(str(x) for x in write),
    )


def _mine(p: Principal) -> Any:
    return or_(TenantMember.user_oid == p.oid, TenantMember.email == p.email)


def record_role(s: Session, p: Principal, tid: uuid.UUID) -> tuple[bool, str | None]:
    """(has access, role). Direct membership, or membership of a family that owns this company
    or of the deal whose deal-only target this is (links marked inherit)."""
    direct = s.scalars(
        select(TenantMember.plan_role).where(TenantMember.tenant_id == tid, _mine(p))
    ).all()
    inherited = s.scalars(
        select(TenantMember.plan_role)
        .join(TenantLink, TenantLink.from_tenant_id == TenantMember.tenant_id)
        .where(TenantLink.to_tenant_id == tid, TenantLink.inherit.is_(True), _mine(p))
    ).all()
    roles = [r for r in (*direct, *inherited) if r != CLIENT_ROLE]  # client access is the portal
    return bool(roles), best_role(roles)


def record_scope(s: Session, tenant: Tenant) -> tuple[tuple[uuid.UUID, ...], tuple[uuid.UUID, ...]]:
    """Records a request on this record may read and write, besides the record itself.

    A family reads and writes the companies it owns (its team works on them). A deal reads its
    target and client parties and writes only a deal-only target. A company sees only itself.
    """
    if tenant.kind == "company":
        return (), ()
    links = s.scalars(select(TenantLink).where(TenantLink.from_tenant_id == tenant.id)).all()
    if tenant.kind == "family":
        owned = tuple(lk.to_tenant_id for lk in links if lk.relation == "owner")
        return owned, owned
    # A deal also reads the companies its client families own, for the structure charts.
    parties = [lk.to_tenant_id for lk in links if lk.relation == "party"]
    linked: list[uuid.UUID] = (
        list(
            s.scalars(
                select(TenantLink.to_tenant_id).where(
                    TenantLink.from_tenant_id.in_(parties), TenantLink.relation == "owner"
                )
            )
        )
        if parties
        else []
    )
    read = tuple(dict.fromkeys([lk.to_tenant_id for lk in links] + linked))
    return read, tuple(lk.to_tenant_id for lk in links if lk.inherit)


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


def full_scope(
    s: Session,
    tenant: Tenant,
    make: Any,
) -> tuple[tuple[uuid.UUID, ...], tuple[uuid.UUID, ...]]:
    """record_scope, run a second time for a deal once its parties are readable (their own
    company links become visible then)."""
    read, write = record_scope(s, tenant)
    if tenant.kind == "deal":
        s.commit()
        s.info["scope"] = make(read, write)
        read, write = record_scope(s, tenant)
    return read, write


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
        has_access, role = record_role(s, p, tid)
        is_firmwide = bool(p.roles & ALL_TENANT_ROLES)
        if not has_access and not is_firmwide:
            raise NOT_FOUND
        if not p.roles:
            raise NOT_FOUND
        for member in s.scalars(
            select(TenantMember).where(_mine(p), TenantMember.user_oid.is_(None))
        ):
            member.user_oid = p.oid  # bind email-invited membership to the Entra object id
        tenant = s.get(Tenant, tid)
        if tenant is None or tenant.status == "deleted":
            raise NOT_FOUND
        read, write = full_scope(
            s, tenant, lambda r, w: principal_scope(p, str(tid), (tid, *r), (tid, *w))
        )
        s.commit()
        s.info["scope"] = principal_scope(p, str(tid), (tid, *read), (tid, *write))
        tenant = s.get(Tenant, tid)
        assert tenant is not None
        ip = request.client.host if request.client else ""
        yield TenantContext(
            db=s,
            principal=p,
            tenant=tenant,
            plan_role=role,
            ip=ip,
            read_ids=read,
            write_ids=write,
        )
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def system_scope(tenant_id: str, user_oid: str = "", user_email: str = "") -> DbScope:
    """Scope for background work on a record: the same records a request on it may use."""
    tid = uuid.UUID(tenant_id)
    s = new_session(DbScope(tenant_id=tenant_id))
    try:
        tenant = s.get(Tenant, tid)
        read, write = (
            full_scope(
                s,
                tenant,
                lambda r, w: DbScope(
                    tenant_id=tenant_id,
                    read_tenants=tuple(str(x) for x in (tid, *r)),
                    write_tenants=tuple(str(x) for x in (tid, *w)),
                ),
            )
            if tenant is not None
            else ((), ())
        )
        s.commit()
    finally:
        s.close()
    return DbScope(
        tenant_id=tenant_id,
        user_oid=user_oid,
        user_email=user_email,
        read_tenants=tuple(str(x) for x in (tid, *read)),
        write_tenants=tuple(str(x) for x in (tid, *write)),
    )
