"""Families, companies and deals: creating records and links inside a request.

A record created during a request is added to the request's read and write lists for the rest
of the transaction (and for later transactions of the same session), so row-level security
lets the request insert the record, its link and its first rows. Only ids the API itself just
created are added this way.
"""

import uuid
from dataclasses import replace
from decimal import Decimal

from sqlalchemy import func, select, text

from app.db import DbScope
from app.models import Ownership, Taxpayer, Tenant, TenantLink
from app.tenancy import TenantContext


def extend_scope(ctx: TenantContext, tid: uuid.UUID, write: bool = True) -> None:
    ctx.read_ids = (*ctx.read_ids, tid)
    if write:
        ctx.write_ids = (*ctx.write_ids, tid)
    scope: DbScope = ctx.db.info["scope"]
    scope = replace(
        scope,
        read_tenants=(*scope.read_tenants, str(tid)),
        write_tenants=(*scope.write_tenants, str(tid)) if write else scope.write_tenants,
    )
    ctx.db.info["scope"] = scope
    ctx.db.execute(
        text(
            "SELECT set_config('app.read_tenants', :r, true),"
            " set_config('app.write_tenants', :w, true)"
        ),
        {"r": ",".join(scope.read_tenants), "w": ",".join(scope.write_tenants)},
    )


def new_record(
    ctx: TenantContext, kind: str, name: str, parent_deal_id: uuid.UUID | None = None
) -> Tenant:
    tid = uuid.uuid4()
    extend_scope(ctx, tid)
    t = Tenant(
        id=tid,
        name=name.strip(),
        kind=kind,
        parent_deal_id=parent_deal_id,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(t)
    ctx.db.flush()
    return t


def link(
    ctx: TenantContext,
    from_id: uuid.UUID,
    to_id: uuid.UUID,
    relation: str,
    inherit: bool,
    role: str = "",
    pct: Decimal | None = None,
) -> TenantLink:
    lk = ctx.db.scalars(
        select(TenantLink).where(
            TenantLink.from_tenant_id == from_id,
            TenantLink.to_tenant_id == to_id,
            TenantLink.relation == relation,
        )
    ).first()
    if lk is None:
        lk = TenantLink(
            from_tenant_id=from_id,
            to_tenant_id=to_id,
            relation=relation,
            inherit=inherit,
            role=role,
            pct=pct,
            created_by=ctx.principal.oid,
        )
        ctx.db.add(lk)
    else:
        lk.inherit, lk.role = inherit, role
        if pct is not None:
            lk.pct = pct
    ctx.db.flush()
    return lk


def owner_links(ctx: TenantContext, company_id: uuid.UUID) -> list[TenantLink]:
    return list(
        ctx.db.scalars(
            select(TenantLink).where(
                TenantLink.to_tenant_id == company_id, TenantLink.relation == "owner"
            )
        )
    )


def refresh_family_pct(
    ctx: TenantContext, entity_tenant_id: uuid.UUID, entity_id: uuid.UUID
) -> None:
    """The family's direct share of a company: its people's ownership rows."""
    if ctx.kind != "family":
        return
    pct = ctx.db.scalar(
        select(func.coalesce(func.sum(Ownership.profit_pct), 0)).where(
            Ownership.owned_entity_id == entity_id,
            Ownership.tenant_id == ctx.tenant_id,
            Ownership.owner_taxpayer_id.in_(select(Taxpayer.id)),
        )
    )
    lk = ctx.db.scalars(
        select(TenantLink).where(
            TenantLink.from_tenant_id == ctx.tenant_id,
            TenantLink.to_tenant_id == entity_tenant_id,
            TenantLink.relation == "owner",
        )
    ).first()
    if lk is not None:
        lk.pct = Decimal(pct or 0)
