"""Firm-level routes: identity, workspace list and create, rate table status, categories."""

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal, current_principal, require
from app.db import scoped_session
from app.models import AppUser, TaxCategory, TaxRate, Tenant, TenantMember
from app.permissions import Action, permissions_for
from app.schemas import TenantCreate
from app.tenancy import firm_session, principal_scope

router = APIRouter()


def tenant_out(t: Tenant) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "name": t.name,
        "ignition_link": t.ignition_link,
        "sharepoint_folder": t.sharepoint_folder,
        "status": t.status,
        "kind": t.kind,
        "created_at": t.created_at.isoformat(),
    }


@router.get("/me")
def me(
    p: Principal = Depends(current_principal), db: Session = Depends(firm_session)
) -> dict[str, Any]:
    db.execute(
        insert(AppUser)
        .values(
            oid=p.oid,
            email=p.email,
            display_name=p.name,
            roles=sorted(p.roles),
            last_seen_at=datetime.now(UTC),
        )
        .on_conflict_do_update(
            index_elements=["oid"],
            set_={
                "email": p.email,
                "display_name": p.name,
                "roles": sorted(p.roles),
                "last_seen_at": datetime.now(UTC),
            },
        )
    )
    return {
        "oid": p.oid,
        "email": p.email,
        "name": p.name,
        "roles": sorted(p.roles),
        "permissions": permissions_for(p.roles),
    }


@router.get("/tenants")
def list_tenants(
    p: Principal = Depends(current_principal), db: Session = Depends(firm_session)
) -> list[dict[str, Any]]:
    if not p.roles:
        return []
    rows = db.scalars(select(Tenant).where(Tenant.status != "deleted").order_by(Tenant.name)).all()
    return [tenant_out(t) for t in rows]


@router.post("/tenants", status_code=201)
def create_tenant(
    body: TenantCreate, request: Request, p: Principal = Depends(require(Action.CREATE_WORKSPACE))
) -> dict[str, Any]:
    tid = uuid.uuid4()
    with scoped_session(principal_scope(p, str(tid))) as db:
        t = Tenant(
            id=tid,
            name=body.name.strip(),
            ignition_link=body.ignition_link.strip(),
            created_by=p.oid,
        )
        db.add(t)
        db.flush()
        role = "partner" if "Partner" in p.roles else "manager" if "Manager" in p.roles else None
        if role:
            db.add(
                TenantMember(
                    tenant_id=tid,
                    user_oid=p.oid,
                    email=p.email,
                    display_name=p.name,
                    plan_role=role,
                )
            )
        audit.record(
            db,
            tenant_id=tid,
            user_oid=p.oid,
            action="tenant.create",
            object_type="tenant",
            object_id=tid,
            after=tenant_out(t),
            ip=request.client.host if request.client else "",
        )
        return tenant_out(t)


@router.get("/tax-categories")
def categories(
    _: Principal = Depends(require(Action.VIEW)), db: Session = Depends(firm_session)
) -> list[dict[str, Any]]:
    return [
        {"code": c.code, "name": c.name, "pl_section": c.pl_section, "m1_rule": c.m1_rule}
        for c in db.scalars(select(TaxCategory).order_by(TaxCategory.sort_order))
    ]


@router.get("/rates/{tax_year}")
def rates(
    tax_year: int, _: Principal = Depends(require(Action.VIEW)), db: Session = Depends(firm_session)
) -> dict[str, Any]:
    rows = db.scalars(
        select(TaxRate)
        .where(TaxRate.tax_year == tax_year)
        .order_by(TaxRate.rate_key, TaxRate.filing_status, TaxRate.seq)
    ).all()
    return {
        "tax_year": tax_year,
        "verified": bool(rows) and all(r.verified for r in rows),
        "rows": [
            {
                "rate_key": r.rate_key,
                "filing_status": r.filing_status,
                "seq": r.seq,
                "threshold": str(r.threshold) if r.threshold is not None else None,
                "rate": str(r.rate) if r.rate is not None else None,
                "amount": str(r.amount) if r.amount is not None else None,
                "authority": r.authority,
                "verified": r.verified,
                "verified_at": r.verified_at.isoformat() if r.verified_at else None,
            }
            for r in rows
        ],
    }


@router.post("/rates/{tax_year}/verify")
def verify_rates(
    tax_year: int,
    request: Request,
    p: Principal = Depends(require(Action.EDIT_RATE_TABLES)),
    db: Session = Depends(firm_session),
) -> dict[str, Any]:
    if "Partner" not in p.roles:
        raise HTTPException(403, "Only a Partner can mark the rate table verified")
    rows = db.scalars(select(TaxRate).where(TaxRate.tax_year == tax_year)).all()
    if not rows:
        raise HTTPException(404, "Not found")
    now = datetime.now(UTC)
    for r in rows:
        r.verified, r.verified_by, r.verified_at = True, p.oid, now
    audit.record(
        db,
        tenant_id=None,
        user_oid=p.oid,
        action="rates.verify",
        object_type="tax_rate_table",
        object_id=str(tax_year),
        after={"rows": len(rows)},
        ip=request.client.host if request.client else "",
    )
    return {"tax_year": tax_year, "verified": True, "rows": len(rows)}
