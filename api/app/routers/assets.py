"""Fixed asset register (per entity, shared by every plan for the client) and the multi-year
projector (per plan)."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.models import AssetClassRow, Entity, FixedAsset, MultiYearProjection, Plan
from app.permissions import Action
from app.routers.common import get_or_404
from app.schemas import AssetCreate, AssetImport, AssetUpdate, MultiYearSettings
from app.services import assets as svc
from app.services import multiyear as my
from app.services.rates import load_rate_table
from app.tenancy import TenantContext, tenant_context
from ez_engine import StructureError

router = APIRouter(prefix="/t/{tenant_id}")


@router.get("/asset-classes")
def asset_classes(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        svc.class_out(r)
        for r in ctx.db.scalars(select(AssetClassRow).order_by(AssetClassRow.sort_order))
    ]


@router.get("/entities/{entity_id}/assets")
def list_assets(
    entity_id: str, ctx: TenantContext = Depends(tenant_context)
) -> list[dict[str, Any]]:
    e = get_or_404(ctx, Entity, entity_id)
    return [
        svc.asset_out(a)
        for a in ctx.db.scalars(
            select(FixedAsset)
            .where(FixedAsset.entity_id == e.id)
            .order_by(FixedAsset.placed_in_service, FixedAsset.description)
        )
    ]


def _check(ctx: TenantContext, a: FixedAsset) -> None:
    with ctx.db.no_autoflush:
        classes = svc.load_classes(ctx.db)
    err = svc.validate(classes, a.class_key, a.cost, a.placed_in_service, a.sec179, a.disposed_on)
    if err:
        raise HTTPException(422, err)


@router.post("/entities/{entity_id}/assets", status_code=201)
def add_asset(
    entity_id: str, body: AssetCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = get_or_404(ctx, Entity, entity_id)
    a = FixedAsset(
        tenant_id=e.tenant_id,
        entity_id=e.id,
        description=body.description.strip(),
        class_key=body.class_key,
        cost=Decimal(body.cost),
        placed_in_service=body.placed_in_service,
        sec179=Decimal(body.sec179),
        bonus_pct=None if body.bonus_pct is None else Decimal(body.bonus_pct),
        bonus_elect_out=body.bonus_elect_out,
        disposed_on=body.disposed_on,
        sale_price=Decimal(body.sale_price),
        note=body.note,
        book_method=body.book_method,
        book_life_months=body.book_life_months,
    )
    _check(ctx, a)
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("asset.create", "fixed_asset", a.id, after=svc.asset_out(a))
    return svc.asset_out(a)


@router.patch("/assets/{asset_id}")
def update_asset(
    asset_id: str, body: AssetUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = get_or_404(ctx, FixedAsset, asset_id)
    before = svc.asset_out(a)
    if body.description is not None:
        a.description = body.description.strip()
    if body.class_key is not None:
        a.class_key = body.class_key
    if body.cost is not None:
        a.cost = Decimal(body.cost)
    if body.placed_in_service is not None:
        a.placed_in_service = body.placed_in_service
    if body.sec179 is not None:
        a.sec179 = Decimal(body.sec179)
    if body.clear_bonus_pct:
        a.bonus_pct = None
    elif body.bonus_pct is not None:
        a.bonus_pct = Decimal(body.bonus_pct)
    if body.bonus_elect_out is not None:
        a.bonus_elect_out = body.bonus_elect_out
    if body.clear_disposal:
        a.disposed_on = None
        a.sale_price = Decimal(0)
    else:
        if body.disposed_on is not None:
            a.disposed_on = body.disposed_on
        if body.sale_price is not None:
            a.sale_price = Decimal(body.sale_price)
    if body.note is not None:
        a.note = body.note
    if body.book_method is not None:
        a.book_method = body.book_method
    if body.book_life_months is not None:
        a.book_life_months = body.book_life_months
    _check(ctx, a)
    ctx.db.flush()
    ctx.audit("asset.update", "fixed_asset", a.id, before, svc.asset_out(a))
    return svc.asset_out(a)


@router.delete("/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = get_or_404(ctx, FixedAsset, asset_id)
    ctx.audit("asset.delete", "fixed_asset", a.id, before=svc.asset_out(a))
    ctx.db.delete(a)


@router.post("/entities/{entity_id}/assets/import")
def import_assets(
    entity_id: str, body: AssetImport, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    """Add assets from CSV text. All rows or none: any bad row returns 422 with every error."""
    ctx.require(Action.EDIT_PLAN_DATA)
    e = get_or_404(ctx, Entity, entity_id)
    rows, errors = svc.parse_csv(body.csv, svc.load_classes(ctx.db))
    if errors:
        raise HTTPException(422, {"message": "Nothing was imported.", "errors": errors[:50]})
    if not rows:
        raise HTTPException(422, "No asset rows found.")
    if len(rows) > 2000:
        raise HTTPException(422, "Import at most 2,000 assets at a time.")
    for r in rows:
        ctx.db.add(FixedAsset(tenant_id=e.tenant_id, entity_id=e.id, note="", **r))
    ctx.db.flush()
    ctx.audit(
        "asset.import",
        "entity",
        e.id,
        after={"count": len(rows), "total_cost": str(sum((r["cost"] for r in rows), Decimal(0)))},
    )
    return {"imported": len(rows)}


@router.get("/plans/{plan_id}/fixed-assets")
def plan_fixed_assets(
    plan_id: str,
    years: int = Query(default=5, ge=1, le=10),
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    """Depreciation schedules for every entity, the plan year and the years after."""
    plan = get_or_404(ctx, Plan, plan_id)
    rates = load_rate_table(ctx.db, plan.tax_year, all_years=True)
    try:
        return svc.schedules(ctx.db, rates, svc.load_classes(ctx.db), plan.tax_year, years)
    except LookupError as e:
        raise HTTPException(422, f"Rate table incomplete: {e}") from e


# Multi-year projector ---------------------------------------------------------------------


def _my_out(plan: Plan, row: MultiYearProjection | None) -> dict[str, Any]:
    return {
        "plan_id": str(plan.id),
        "settings": row.settings if row and row.settings else my.default_settings(plan),
        "result": row.result if row else None,
        "computed_at": row.computed_at.isoformat() if row and row.computed_at else None,
        "snapshot_hash": row.snapshot_hash if row else "",
    }


@router.get("/plans/{plan_id}/multiyear")
def get_multiyear(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    return _my_out(plan, my.get_row(ctx.db, plan))


def _validate_settings(ctx: TenantContext, plan: Plan, s: MultiYearSettings) -> None:
    if s.exit and s.exit.enabled:
        if not plan.tax_year <= s.exit.year < plan.tax_year + s.years:
            raise HTTPException(422, "The exit year must be one of the projected years.")
        e = get_or_404(ctx, Entity, s.exit.entity_id)
        if s.exit.apply_qsbs and e.return_form != "1120":
            raise HTTPException(422, "QSBS applies only to C corporation stock.")
        if s.exit.apply_qsbs and s.exit.kind != "stock":
            raise HTTPException(422, "QSBS applies only to a stock sale.")
    for eg in s.entity_growth:
        get_or_404(ctx, Entity, eg.entity_id)


@router.put("/plans/{plan_id}/multiyear")
def save_multiyear(
    plan_id: str, body: MultiYearSettings, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    _validate_settings(ctx, plan, body)
    row = my.get_row(ctx.db, plan)
    before = row.settings if row else None
    if row is None:
        row = MultiYearProjection(tenant_id=ctx.tenant_id, plan_id=plan.id)
        ctx.db.add(row)
    row.settings = body.model_dump(mode="json")
    row.updated_at = datetime.now(UTC)
    ctx.db.flush()
    ctx.audit("multiyear.settings", "multiyear_projection", row.id, before, row.settings)
    return _my_out(plan, row)


@router.post("/plans/{plan_id}/multiyear/run")
def run_multiyear(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    row = my.get_row(ctx.db, plan)
    if row is None:
        row = MultiYearProjection(
            tenant_id=ctx.tenant_id, plan_id=plan.id, settings=my.default_settings(plan)
        )
        ctx.db.add(row)
        ctx.db.flush()
    _validate_settings(ctx, plan, MultiYearSettings.model_validate(row.settings))
    try:
        result, h = my.run(ctx.db, plan, row.settings)
    except LookupError as e:
        raise HTTPException(422, f"Rate table incomplete: {e}") from e
    except StructureError as e:
        raise HTTPException(422, f"Ownership structure: {e}") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    row.result = result
    row.snapshot_hash = h
    row.computed_at = datetime.now(UTC)
    row.computed_by = ctx.principal.oid
    ctx.db.flush()
    ctx.audit(
        "multiyear.run",
        "multiyear_projection",
        row.id,
        after={
            "snapshot_hash": h,
            "total_tax": result["total_tax"],
            "exit": bool(result.get("exit")),
        },
    )
    return _my_out(plan, row)
