"""Workspace, team, entities, taxpayers, ownership, plans, activity."""

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import crypto
from app.models import AuditEvent, Entity, Ownership, Plan, QboConnection, Taxpayer, TenantMember
from app.permissions import Action
from app.routers.common import get_or_404, parse_id
from app.routers.firm import tenant_out
from app.schemas import (
    EntityCreate,
    EntityUpdate,
    MemberCreate,
    OwnershipCreate,
    PlanCreate,
    TaxpayerCreate,
    TenantUpdate,
)
from app.services.periods import plan_periods
from app.tenancy import TenantContext, tenant_context

router = APIRouter(prefix="/t/{tenant_id}")


def member_out(m: TenantMember) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "email": m.email,
        "display_name": m.display_name,
        "plan_role": m.plan_role,
        "linked": m.user_oid is not None,
    }


def entity_out(e: Entity, conn: QboConnection | None = None) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "legal_name": e.legal_name,
        "return_form": e.return_form,
        "fye_month": e.fye_month,
        "books_source": e.books_source,
        "ein_on_file": e.ein_enc is not None,
        "qbo_status": conn.status if conn else "not_connected",
    }


def plan_out(p: Plan) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "tax_year": p.tax_year,
        "status": p.status,
        "ytd_period_end": p.ytd_period_end.isoformat(),
        "basis": p.basis,
    }


@router.get("")
def workspace(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return tenant_out(ctx.tenant) | {
        "plan_role": ctx.plan_role,
        "can": {a.value: ctx.can(a) for a in Action},
    }


@router.patch("")
def update_workspace(
    body: TenantUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    before = tenant_out(ctx.tenant)
    if body.name is not None:
        ctx.tenant.name = body.name.strip()
    if body.ignition_link is not None:
        ctx.tenant.ignition_link = body.ignition_link.strip()
    ctx.audit("tenant.update", "tenant", ctx.tenant.id, before, tenant_out(ctx.tenant))
    return tenant_out(ctx.tenant)


@router.get("/members")
def members(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    rows = ctx.db.scalars(
        select(TenantMember)
        .where(TenantMember.tenant_id == ctx.tenant_id)
        .order_by(TenantMember.email)
    )
    return [member_out(m) for m in rows]


@router.post("/members", status_code=201)
def add_member(body: MemberCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.MANAGE_TEAM)
    m = TenantMember(
        tenant_id=ctx.tenant_id,
        email=body.email,
        display_name=body.display_name,
        plan_role=body.plan_role,
    )
    ctx.db.add(m)
    try:
        ctx.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "That email is already on the team") from e
    ctx.audit("member.add", "tenant_member", m.id, after=member_out(m))
    return member_out(m)


@router.delete("/members/{member_id}", status_code=204)
def remove_member(member_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.MANAGE_TEAM)
    m = get_or_404(ctx, TenantMember, member_id)
    ctx.audit("member.remove", "tenant_member", m.id, before=member_out(m))
    ctx.db.delete(m)


@router.get("/entities")
def entities(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    conns = {c.entity_id: c for c in ctx.db.scalars(select(QboConnection))}
    return [
        entity_out(e, conns.get(e.id))
        for e in ctx.db.scalars(select(Entity).order_by(Entity.legal_name))
    ]


@router.post("/entities", status_code=201)
def add_entity(body: EntityCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    e = Entity(
        tenant_id=ctx.tenant_id,
        legal_name=body.legal_name.strip(),
        return_form=body.return_form,
        fye_month=body.fye_month,
        books_source=body.books_source,
    )
    if body.ein:
        e.ein_enc = crypto.encrypt(str(ctx.tenant_id), "ein", body.ein.replace("-", ""))
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("entity.create", "entity", e.id, after=entity_out(e))
    return entity_out(e)


@router.patch("/entities/{entity_id}")
def update_entity(
    entity_id: str, body: EntityUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    e = get_or_404(ctx, Entity, entity_id)
    if body.return_form is None and body.books_source is None:
        raise HTTPException(422, "Nothing to update")
    before = entity_out(e)
    if body.return_form is not None:
        e.return_form = body.return_form
    if body.books_source is not None:
        e.books_source = body.books_source
    ctx.db.flush()
    ctx.audit("entity.update", "entity", e.id, before=before, after=entity_out(e))
    return entity_out(e)


@router.get("/entities/{entity_id}")
def entity(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    e = get_or_404(ctx, Entity, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    return entity_out(e, conn)


@router.get("/taxpayers")
def taxpayers(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        {
            "id": str(t.id),
            "display_name": t.display_name,
            "type": t.type,
            "filing_status": t.filing_status,
        }
        for t in ctx.db.scalars(select(Taxpayer).order_by(Taxpayer.display_name))
    ]


@router.post("/taxpayers", status_code=201)
def add_taxpayer(
    body: TaxpayerCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    t = Taxpayer(
        tenant_id=ctx.tenant_id,
        display_name=body.display_name.strip(),
        type=body.type,
        filing_status=body.filing_status,
    )
    ctx.db.add(t)
    ctx.db.flush()
    out = {
        "id": str(t.id),
        "display_name": t.display_name,
        "type": t.type,
        "filing_status": t.filing_status,
    }
    ctx.audit("taxpayer.create", "taxpayer", t.id, after=out)
    return out


@router.get("/ownership")
def ownership(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        {
            "id": str(o.id),
            "owner_taxpayer_id": str(o.owner_taxpayer_id),
            "owned_entity_id": str(o.owned_entity_id),
            "profit_pct": str(o.profit_pct),
        }
        for o in ctx.db.scalars(select(Ownership))
    ]


@router.post("/ownership", status_code=201)
def add_ownership(
    body: OwnershipCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    t = get_or_404(ctx, Taxpayer, body.owner_taxpayer_id)
    e = get_or_404(ctx, Entity, body.owned_entity_id)
    existing = ctx.db.scalar(
        select(func.coalesce(func.sum(Ownership.profit_pct), 0)).where(
            Ownership.owned_entity_id == e.id
        )
    )
    if Decimal(existing or 0) + Decimal(body.profit_pct) > 100:
        raise HTTPException(422, "Ownership of this entity would exceed 100%")
    o = Ownership(
        tenant_id=ctx.tenant_id,
        owner_taxpayer_id=t.id,
        owned_entity_id=e.id,
        profit_pct=Decimal(body.profit_pct),
    )
    ctx.db.add(o)
    try:
        ctx.db.flush()
    except IntegrityError as ex:
        raise HTTPException(409, "This owner already has a share of this entity") from ex
    out = {
        "id": str(o.id),
        "owner_taxpayer_id": str(t.id),
        "owned_entity_id": str(e.id),
        "profit_pct": str(o.profit_pct),
    }
    ctx.audit("ownership.create", "ownership", o.id, after=out)
    return out


@router.delete("/ownership/{ownership_id}", status_code=204)
def remove_ownership(ownership_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    o = get_or_404(ctx, Ownership, ownership_id)
    ctx.audit(
        "ownership.remove",
        "ownership",
        o.id,
        before={
            "owner_taxpayer_id": str(o.owner_taxpayer_id),
            "owned_entity_id": str(o.owned_entity_id),
            "profit_pct": str(o.profit_pct),
        },
    )
    ctx.db.delete(o)


@router.get("/plans")
def plans(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [plan_out(p) for p in ctx.db.scalars(select(Plan).order_by(Plan.tax_year.desc()))]


@router.post("/plans", status_code=201)
def add_plan(body: PlanCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    for e in ctx.db.scalars(select(Entity)):
        try:
            plan_periods(body.tax_year, e.fye_month, body.ytd_period_end)
        except ValueError as ex:
            raise HTTPException(422, f"{e.legal_name}: {ex}") from ex
    p = Plan(
        tenant_id=ctx.tenant_id,
        tax_year=body.tax_year,
        ytd_period_end=body.ytd_period_end,
        basis=body.basis,
    )
    ctx.db.add(p)
    try:
        ctx.db.flush()
    except IntegrityError as ex:
        raise HTTPException(409, "A plan for that tax year already exists") from ex
    ctx.audit("plan.create", "plan", p.id, after=plan_out(p))
    return plan_out(p)


@router.get("/plans/{plan_id}")
def plan(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return plan_out(get_or_404(ctx, Plan, plan_id))


@router.get("/activity")
def activity(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    rows = ctx.db.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == ctx.tenant_id)
        .order_by(AuditEvent.id.desc())
        .limit(200)
    )
    return [
        {
            "at": a.at.isoformat(),
            "user_oid": a.user_oid,
            "action": a.action,
            "object_type": a.object_type,
            "object_id": a.object_id,
        }
        for a in rows
    ]


__all__ = ["parse_id", "router"]
