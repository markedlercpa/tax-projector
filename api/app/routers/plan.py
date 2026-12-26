"""Projections, adjustments, calculation and Draft PDF."""

import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select

from app.jobs.queue import enqueue
from app.models import (
    CalcRun,
    Deliverable,
    Entity,
    ManualAdjustment,
    Ownership,
    Plan,
    PlanInput,
    ProjectionLine,
    TaxCategory,
    Taxpayer,
)
from app.permissions import Action
from app.routers.common import get_or_404
from app.schemas import (
    AdjustmentCreate,
    AdjustmentUpdate,
    CompScenario,
    EntityScenario,
    PlanInputsUpdate,
    ProjectionUpdate,
)
from app.services import calc
from app.services.plan_status import plan_status
from app.services.projections import PL_SECTIONS, build_grid, source_plan
from app.services.rates import rates_verified
from app.tenancy import NOT_FOUND, TenantContext, tenant_context
from ez_engine import StructureError
from ez_engine.catalog import BY_KEY, ENTITY_INPUTS, OWNER_INPUTS, TAXPAYER_INPUTS, InputDef

router = APIRouter(prefix="/t/{tenant_id}")


def _own_books(ctx: TenantContext, plan: Plan, e: Entity) -> None:
    """Refuse edits to a company's projections from a family plan that takes its K-1."""
    if source_plan(ctx.db, plan, e).id != plan.id:
        raise HTTPException(
            409,
            f"{e.legal_name}'s projections come from the company's own business tax plan. "
            "Edit them there.",
        )


@router.get("/plans/{plan_id}/status")
def status(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    return plan_status(ctx.db, plan) | {"rates_verified": rates_verified(ctx.db, plan.tax_year)}


@router.get("/plans/{plan_id}/entities/{entity_id}/projections")
def projections(
    plan_id: str, entity_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, entity_id)
    src = source_plan(ctx.db, plan, e)
    g = build_grid(ctx.db, src, e)
    return {
        "source_plan": (
            {
                "plan_id": str(src.id),
                "tenant_id": str(src.tenant_id),
                "ytd_period_end": src.ytd_period_end.isoformat(),
            }
            if src.id != plan.id
            else None
        ),
        "plan_id": str(plan.id),
        "entity_id": str(e.id),
        "entity_name": e.legal_name,
        "batch_id": str(g.batch.id) if g.batch else None,
        "months_covered": g.months_covered,
        "rows": g.rows,
        "totals": g.totals,
        "rates_verified": rates_verified(ctx.db, plan.tax_year),
    }


@router.put("/plans/{plan_id}/entities/{entity_id}/projections/{code}")
def set_method(
    plan_id: str,
    entity_id: str,
    code: str,
    body: ProjectionUpdate,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, entity_id)
    cat = ctx.db.get(TaxCategory, code)
    if cat is None or cat.pl_section not in PL_SECTIONS:
        raise NOT_FOUND
    _own_books(ctx, plan, e)
    if body.method == "fixed" and body.fixed_monthly is None:
        raise HTTPException(422, "Fixed needs a monthly amount")
    pl = ctx.db.scalars(
        select(ProjectionLine).where(
            ProjectionLine.plan_id == plan.id,
            ProjectionLine.entity_id == e.id,
            ProjectionLine.tax_category_code == code,
        )
    ).first()
    before = {"method": pl.method, "fixed_monthly": pl.fixed_monthly} if pl else None
    if pl is None:
        pl = ProjectionLine(
            tenant_id=ctx.tenant_id,
            plan_id=plan.id,
            entity_id=e.id,
            tax_category_code=code,
            method=body.method,
        )
        ctx.db.add(pl)
    pl.method = body.method
    pl.fixed_monthly = (
        Decimal(body.fixed_monthly) if body.method == "fixed" and body.fixed_monthly else None
    )
    ctx.db.flush()
    ctx.audit(
        "projection.method",
        "projection_line",
        pl.id,
        before,
        {"category": code, "method": pl.method, "fixed_monthly": pl.fixed_monthly},
    )
    return projections(plan_id, entity_id, ctx)


def adj_out(a: ManualAdjustment) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "target_kind": a.target_kind,
        "entity_id": str(a.entity_id) if a.entity_id else None,
        "tax_category_code": a.tax_category_code,
        "taxpayer_id": str(a.taxpayer_id) if a.taxpayer_id else None,
        "amount": str(a.amount),
        "reason": a.reason,
        "category": a.category,
        "source_note": a.source_note,
        "created_by": a.created_by,
        "created_at": a.created_at.isoformat(),
    }


@router.get("/plans/{plan_id}/adjustments")
def adjustments(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    plan = get_or_404(ctx, Plan, plan_id)
    return [
        adj_out(a)
        for a in ctx.db.scalars(
            select(ManualAdjustment)
            .where(ManualAdjustment.plan_id == plan.id)
            .order_by(ManualAdjustment.created_at)
        )
    ]


@router.post("/plans/{plan_id}/adjustments", status_code=201)
def add_adjustment(
    plan_id: str, body: AdjustmentCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    a = ManualAdjustment(
        tenant_id=ctx.tenant_id,
        plan_id=plan.id,
        target_kind=body.target_kind,
        amount=Decimal(body.amount),
        reason=body.reason,
        category=body.category,
        source_note=body.source_note,
        created_by=ctx.principal.oid,
    )
    if body.target_kind == "projection":
        if not body.entity_id or not body.tax_category_code:
            raise HTTPException(422, "An override needs an entity and a tax category")
        ent = get_or_404(ctx, Entity, body.entity_id)
        _own_books(ctx, plan, ent)
        a.entity_id = ent.id
        cat = ctx.db.get(TaxCategory, body.tax_category_code)
        if cat is None or cat.pl_section not in PL_SECTIONS:
            raise HTTPException(422, "Unknown tax category")
        a.tax_category_code = cat.code
    else:
        if not body.taxpayer_id:
            raise HTTPException(422, "W-2 wages need a taxpayer")
        a.taxpayer_id = get_or_404(ctx, Taxpayer, body.taxpayer_id).id
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("adjustment.create", "manual_adjustment", a.id, after=adj_out(a))
    return adj_out(a)


@router.patch("/plans/{plan_id}/adjustments/{adjustment_id}")
def update_adjustment(
    plan_id: str,
    adjustment_id: str,
    body: AdjustmentUpdate,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    a = get_or_404(ctx, ManualAdjustment, adjustment_id)
    if a.plan_id != plan.id:
        raise NOT_FOUND
    before = adj_out(a)
    if body.amount is not None:
        a.amount = Decimal(body.amount)
    if body.reason is not None:
        a.reason = body.reason
    if body.category is not None:
        a.category = body.category
    if body.source_note is not None:
        a.source_note = body.source_note
    ctx.db.flush()
    ctx.audit("adjustment.update", "manual_adjustment", a.id, before, adj_out(a))
    return adj_out(a)


@router.delete("/plans/{plan_id}/adjustments/{adjustment_id}", status_code=204)
def delete_adjustment(
    plan_id: str, adjustment_id: str, ctx: TenantContext = Depends(tenant_context)
) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    a = get_or_404(ctx, ManualAdjustment, adjustment_id)
    if a.plan_id != plan.id:
        raise NOT_FOUND
    ctx.audit("adjustment.delete", "manual_adjustment", a.id, before=adj_out(a))
    ctx.db.delete(a)


def run_out(r: CalcRun) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "snapshot_hash": r.snapshot_hash,
        "created_at": r.created_at.isoformat(),
        "rates_verified": r.rates_verified,
        "results": r.results,
    }


@router.post("/plans/{plan_id}/calculate")
def calculate(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    try:
        r = calc.run(ctx.db, plan, ctx.principal.oid, ctx.tenant_id)
    except LookupError as e:
        raise HTTPException(422, f"Rate table incomplete: {e}") from e
    except StructureError as e:
        raise HTTPException(422, f"Ownership structure: {e}") from e
    ctx.audit(
        "calc.run",
        "calc_run",
        r.id,
        after={
            "snapshot_hash": r.snapshot_hash,
            "projected_federal_tax": r.results["projected_federal_tax"],
        },
    )
    return run_out(r)


@router.get("/plans/{plan_id}/calculation")
def latest_calculation(
    plan_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    r = ctx.db.scalars(
        select(CalcRun).where(CalcRun.plan_id == plan.id).order_by(CalcRun.created_at.desc())
    ).first()
    if r is None:
        raise NOT_FOUND
    return run_out(r)


def deliv_out(d: Deliverable) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "version": d.version,
        "status": d.status,
        "is_draft": d.is_draft,
        "error": d.error,
        "calc_run_id": str(d.calc_run_id),
        "created_at": d.created_at.isoformat(),
        "shared_at": d.shared_at.isoformat() if d.shared_at else None,
    }


@router.post("/plans/{plan_id}/pdf", status_code=202)
def request_pdf(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    r = ctx.db.scalars(
        select(CalcRun).where(CalcRun.plan_id == plan.id).order_by(CalcRun.created_at.desc())
    ).first()
    if r is None:
        raise HTTPException(409, "Run the calculation first")
    version = (
        ctx.db.scalar(select(func.max(Deliverable.version)).where(Deliverable.plan_id == plan.id))
        or 0
    ) + 1
    d = Deliverable(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        plan_id=plan.id,
        calc_run_id=r.id,
        version=version,
        status="queued",
        is_draft=True,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(d)
    ctx.audit(
        "deliverable.request",
        "deliverable",
        d.id,
        after={"version": version, "calc_run_id": str(r.id)},
    )
    ctx.db.commit()
    enqueue("render_pdf", tenant_id=str(ctx.tenant_id), deliverable_id=str(d.id))
    ctx.db.refresh(d)
    return deliv_out(d)


@router.get("/plans/{plan_id}/deliverables")
def deliverables(
    plan_id: str, ctx: TenantContext = Depends(tenant_context)
) -> list[dict[str, Any]]:
    plan = get_or_404(ctx, Plan, plan_id)
    return [
        deliv_out(d)
        for d in ctx.db.scalars(
            select(Deliverable)
            .where(Deliverable.plan_id == plan.id)
            .order_by(Deliverable.version.desc())
        )
    ]


@router.get("/deliverables/{deliverable_id}/download")
def download(deliverable_id: str, ctx: TenantContext = Depends(tenant_context)) -> Response:
    d = get_or_404(ctx, Deliverable, deliverable_id)
    if d.status != "ready" or d.pdf is None:
        raise HTTPException(409, "The PDF is not ready")
    plan = ctx.db.get(Plan, d.plan_id)
    assert plan is not None
    ctx.audit("deliverable.download", "deliverable", d.id, after={"version": d.version})
    name = f"{ctx.tenant.name} {plan.tax_year} Tax Plan {d.created_at:%Y-%m-%d}.pdf"
    safe = "".join(ch for ch in name if ch.isalnum() or ch in " .-_")
    return Response(
        d.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe}"'},
    )


def _def_out(d: InputDef) -> dict[str, Any]:
    return {
        "key": d.key,
        "scope": d.scope,
        "group": d.group,
        "label": d.label,
        "kind": d.kind,
        "help": d.help,
        "forms": list(d.forms),
    }


def _input_out(r: PlanInput) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "scope": r.scope,
        "taxpayer_id": str(r.taxpayer_id) if r.taxpayer_id else None,
        "entity_id": str(r.entity_id) if r.entity_id else None,
        "key": r.key,
        "amount": str(r.amount),
        "note": r.note,
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("/plans/{plan_id}/inputs")
def plan_inputs(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    rows = ctx.db.scalars(select(PlanInput).where(PlanInput.plan_id == plan.id))
    return {
        "catalog": {
            "taxpayer": [_def_out(d) for d in TAXPAYER_INPUTS],
            "entity": [_def_out(d) for d in ENTITY_INPUTS],
            "owner": [_def_out(d) for d in OWNER_INPUTS],
        },
        "values": [_input_out(r) for r in rows],
    }


@router.put("/plans/{plan_id}/inputs")
def set_plan_inputs(
    plan_id: str, body: PlanInputsUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    changed = []
    for v in body.values:
        d = BY_KEY.get((v.scope, v.key))
        if d is None:
            raise HTTPException(422, f"Unknown input {v.scope}.{v.key}")
        tp: Taxpayer | None = None
        ent: Entity | None = None
        if v.scope in ("taxpayer", "owner"):
            if v.taxpayer_id is None:
                raise HTTPException(422, "taxpayer_id is required")
            tp = get_or_404(ctx, Taxpayer, v.taxpayer_id)
        if v.scope in ("entity", "owner"):
            if v.entity_id is None:
                raise HTTPException(422, "entity_id is required")
            ent = get_or_404(ctx, Entity, v.entity_id)
        if v.scope == "owner" and tp is not None and ent is not None:
            owns = ctx.db.scalar(
                select(func.count())
                .select_from(Ownership)
                .where(Ownership.owner_taxpayer_id == tp.id, Ownership.owned_entity_id == ent.id)
            )
            if not owns:
                raise HTTPException(422, f"{tp.display_name} does not own {ent.legal_name}")
        if v.amount is not None:
            amt = Decimal(v.amount)
            if d.kind == "flag" and amt not in (0, 1):
                raise HTTPException(422, f"{d.label}: use 0 or 1")
            if d.kind == "count" and (amt < 0 or amt != amt.to_integral_value()):
                raise HTTPException(422, f"{d.label}: enter a whole number")
            if d.kind == "percent" and not 0 <= amt <= 100:
                raise HTTPException(422, f"{d.label}: enter a percent from 0 to 100")
            if d.forms and ent is not None and ent.return_form not in d.forms:
                raise HTTPException(422, f"{d.label} applies to {', '.join(d.forms)} only")
        q = select(PlanInput).where(
            PlanInput.plan_id == plan.id,
            PlanInput.scope == v.scope,
            PlanInput.key == v.key,
            PlanInput.taxpayer_id == tp.id if tp else PlanInput.taxpayer_id.is_(None),
            PlanInput.entity_id == ent.id if ent else PlanInput.entity_id.is_(None),
        )
        row = ctx.db.scalars(q).first()
        before = _input_out(row) if row else None
        if v.amount is None:
            if row is not None:
                ctx.db.delete(row)
                ctx.audit("plan_input.remove", "plan_input", row.id, before=before)
            continue
        if row is None:
            row = PlanInput(
                tenant_id=ctx.tenant_id,
                plan_id=plan.id,
                scope=v.scope,
                taxpayer_id=tp.id if tp else None,
                entity_id=ent.id if ent else None,
                key=v.key,
                amount=Decimal(v.amount),
                note=v.note,
                updated_by=ctx.principal.oid,
            )
            ctx.db.add(row)
        else:
            row.amount = Decimal(v.amount)
            row.note = v.note
            row.updated_by = ctx.principal.oid
            row.updated_at = func.now()
        ctx.db.flush()
        ctx.db.refresh(row)
        changed.append(_input_out(row))
        ctx.audit("plan_input.set", "plan_input", row.id, before=before, after=changed[-1])
    return {"changed": changed}


@router.post("/plans/{plan_id}/scenarios/compensation")
def comp_scenario(
    plan_id: str, body: CompScenario, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, body.entity_id)
    try:
        return calc.comp_scenarios(ctx.db, plan, str(e.id), [Decimal(a) for a in body.amounts])
    except LookupError as ex:
        raise HTTPException(422, f"Rate table incomplete: {ex}") from ex
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex


@router.post("/plans/{plan_id}/scenarios/entity-choice")
def entity_choice(
    plan_id: str, body: EntityScenario, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, body.entity_id)
    try:
        return calc.entity_scenarios(
            ctx.db,
            plan,
            str(e.id),
            Decimal(body.officer_comp) if body.officer_comp is not None else None,
            Decimal(body.dividends) if body.dividends is not None else None,
        )
    except LookupError as ex:
        raise HTTPException(422, f"Rate table incomplete: {ex}") from ex
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
