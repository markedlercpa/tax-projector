"""Families and companies: links between records, owners, and the signed-in user's home."""

import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, current_principal
from app.models import ClosePeriod, Deal, Entity, Plan, Tenant, TenantLink
from app.permissions import ALL_TENANT_ROLES, RECORD_ROLE_RANK, Action
from app.routers.common import parse_id
from app.schemas import Strict
from app.services import records
from app.tenancy import (
    NOT_FOUND,
    TenantContext,
    firm_session,
    principal_scope,
    record_role,
    tenant_context,
)

router = APIRouter()


class CompanyLink(Strict):
    company_id: str
    pct: str | None = Field(default=None, pattern=r"^\d{1,3}(\.\d{1,4})?$")


def _can_manage(ctx: TenantContext, tid: uuid.UUID) -> bool:
    """The user may link this record: firm-wide, or a Manager or Partner on it."""
    if ctx.principal.roles & ALL_TENANT_ROLES:
        return True
    has, role = record_role(ctx.db, ctx.principal, tid)
    return has and role is not None and RECORD_ROLE_RANK[role] >= RECORD_ROLE_RANK["manager"]


@router.post("/t/{tenant_id}/companies", status_code=201)
def link_company(body: CompanyLink, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Add an existing company to this family (a company owned by more than one family)."""
    ctx.require(Action.CREATE_WORKSPACE)
    if ctx.kind != "family":
        raise HTTPException(409, "Companies are linked to families")
    cid = parse_id(body.company_id)
    company = ctx.db.get(Tenant, cid)
    if company is None or company.kind != "company" or not _can_manage(ctx, cid):
        raise NOT_FOUND
    records.extend_scope(ctx, cid)
    pct = Decimal(body.pct) if body.pct is not None else Decimal(0)
    lk = records.link(ctx, ctx.tenant_id, cid, "owner", inherit=True, pct=pct)
    ctx.audit("company.link", "tenant", cid, after={"family_id": str(ctx.tenant_id)})
    return {"company_id": str(cid), "family_id": str(ctx.tenant_id), "pct": str(lk.pct or 0)}


@router.get("/t/{tenant_id}/owners")
def owners(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    """Families that own this company, with each family's direct share."""
    out = []
    for lk in records.owner_links(ctx, ctx.tenant_id):
        fam = ctx.db.get(Tenant, lk.from_tenant_id)
        out.append(
            {
                "family_id": str(lk.from_tenant_id),
                "family_name": fam.name if fam else "",
                "pct": str(lk.pct) if lk.pct is not None else None,
            }
        )
    return sorted(out, key=lambda o: o["family_name"])


@router.get("/t/{tenant_id}/companies")
def companies(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    """Companies this family owns."""
    links = ctx.db.scalars(
        select(TenantLink).where(
            TenantLink.from_tenant_id == ctx.tenant_id, TenantLink.relation == "owner"
        )
    ).all()
    out = []
    for lk in links:
        t = ctx.db.get(Tenant, lk.to_tenant_id)
        if t is None or t.status == "deleted":
            continue
        e = ctx.db.scalars(select(Entity).where(Entity.tenant_id == t.id)).first()
        out.append(
            {
                "id": str(t.id),
                "name": t.name,
                "entity_id": str(e.id) if e else None,
                "return_form": e.return_form if e else None,
                "pct": str(lk.pct) if lk.pct is not None else None,
            }
        )
    return sorted(out, key=lambda c: c["name"])


def _summary(db: Session, t: Tenant, links: list[TenantLink]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(t.id),
        "name": t.name,
        "kind": t.kind,
        "status": t.status,
        "created_at": t.created_at.isoformat(),
    }
    if t.kind == "company":
        out["families"] = [
            {"id": str(lk.from_tenant_id), "pct": str(lk.pct) if lk.pct is not None else None}
            for lk in links
            if lk.to_tenant_id == t.id and lk.relation == "owner"
        ]
        out["deal_only"] = t.parent_deal_id is not None
    if t.kind == "family":
        out["companies"] = [
            str(lk.to_tenant_id)
            for lk in links
            if lk.from_tenant_id == t.id and lk.relation == "owner"
        ]
    return out


@router.get("/home")
def home(
    p: Principal = Depends(current_principal), db: Session = Depends(firm_session)
) -> dict[str, Any]:
    """Families, companies and deals the user can open, with what needs attention."""
    if not p.roles:
        return {"families": [], "companies": [], "deals": [], "open_closes": [], "plans": []}
    tenants = db.scalars(
        select(Tenant).where(Tenant.status != "deleted").order_by(Tenant.name)
    ).all()
    names = {t.id: t.name for t in tenants}
    # Read the records found above (and nothing else) for their closes, plans and deals.
    db.commit()
    db.info["scope"] = principal_scope(p, "", tuple(names))
    links = list(db.scalars(select(TenantLink)))
    rows = [_summary(db, t, links) for t in tenants]
    for r in rows:
        for f in r.get("families", []):
            f["name"] = names.get(uuid.UUID(f["id"]), "")
    deals = [r for r in rows if r["kind"] == "deal"]
    by_deal = {str(d.tenant_id): d for d in db.scalars(select(Deal))}
    for r in deals:
        d = by_deal.get(r["id"])
        if d is not None:
            r |= {"side": d.side, "stage": d.stage, "deal_status": d.status}
    return {
        "families": [r for r in rows if r["kind"] == "family"],
        "companies": [r for r in rows if r["kind"] == "company" and not r.get("deal_only")],
        "deals": deals,
        "open_closes": [
            {
                "company_id": str(c.tenant_id),
                "company": names.get(c.tenant_id, ""),
                "period_end": c.period_end.isoformat(),
            }
            for c in db.scalars(select(ClosePeriod).where(ClosePeriod.status != "closed"))
            if c.tenant_id in names
        ],
        "plans": [
            {
                "record_id": str(pl.tenant_id),
                "record": names.get(pl.tenant_id, ""),
                "plan_id": str(pl.id),
                "tax_year": pl.tax_year,
                "status": pl.status,
            }
            for pl in db.scalars(select(Plan).order_by(Plan.tax_year.desc()))
            if pl.tenant_id in names
        ],
    }
