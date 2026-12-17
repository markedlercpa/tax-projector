"""Books pull, import batches and account mapping."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.jobs.queue import enqueue
from app.models import Account, Entity, ImportBatch, Plan, QboConnection, TaxCategory, TbLine
from app.permissions import Action
from app.routers.common import get_or_404
from app.schemas import BulkMapping, MappingUpdate, TbEntry
from app.services import deletion, tb_entry
from app.services import qbo as qbo_service
from app.tenancy import TenantContext, tenant_context

router = APIRouter(prefix="/t/{tenant_id}")


def batch_out(b: ImportBatch) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "plan_id": str(b.plan_id),
        "entity_id": str(b.entity_id),
        "source": b.source,
        "status": b.status,
        "row_count": b.row_count,
        "hash": b.hash,
        "as_of_py_fye": b.as_of_py_fye.isoformat(),
        "as_of_py_ytd": b.as_of_py_ytd.isoformat(),
        "as_of_cy_ytd": b.as_of_cy_ytd.isoformat(),
        "error": b.error,
        "created_at": b.created_at.isoformat(),
        "committed_at": b.committed_at.isoformat() if b.committed_at else None,
    }


def account_out(a: Account) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "source_account_id": a.source_account_id,
        "name": a.name,
        "acct_type": a.acct_type,
        "active": a.active,
        "tax_category_code": a.tax_category_code,
        "suggested_category_code": a.suggested_category_code,
    }


@router.post("/plans/{plan_id}/entities/{entity_id}/pull", status_code=202)
def pull(
    plan_id: str, entity_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, entity_id)
    if e.books_source != "qbo":
        raise HTTPException(409, "This entity's books are imported or entered, not pulled")
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    if conn is None or conn.status != "connected":
        raise HTTPException(409, "Connect QuickBooks for this entity first")
    b = qbo_service.new_batch(plan, e, ctx.principal.oid)
    ctx.db.add(b)
    ctx.audit("import.queue", "import_batch", b.id, after={"entity_id": str(e.id)})
    ctx.db.commit()
    enqueue("pull_books", tenant_id=str(ctx.tenant_id), batch_id=str(b.id), actor=ctx.principal.oid)
    ctx.db.refresh(b)
    return batch_out(b)


@router.get("/tb/account-types")
def account_types(ctx: TenantContext = Depends(tenant_context)) -> list[str]:
    return list(tb_entry.ACCOUNT_TYPES)


@router.post("/plans/{plan_id}/entities/{entity_id}/tb", status_code=201)
def enter_tb(
    plan_id: str, entity_id: str, body: TbEntry, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    plan = get_or_404(ctx, Plan, plan_id)
    e = get_or_404(ctx, Entity, entity_id)
    if e.books_source == "qbo":
        raise HTTPException(409, "Set this entity's books source to import or manual entry first")
    b = tb_entry.enter_tb(ctx.db, plan, e, body, ctx.principal.oid)
    ctx.audit(
        f"import.{body.source}",
        "import_batch",
        b.id,
        after={
            "entity_id": str(e.id),
            "rows": b.row_count,
            "hash": b.hash,
            "file_name": body.file_name,
        },
    )
    return batch_out(b)


@router.get("/plans/{plan_id}/batches")
def batches(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    plan = get_or_404(ctx, Plan, plan_id)
    rows = ctx.db.scalars(
        select(ImportBatch)
        .where(ImportBatch.plan_id == plan.id)
        .order_by(ImportBatch.created_at.desc())
    )
    return [batch_out(b) for b in rows]


@router.get("/batches/{batch_id}")
def batch(batch_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    b = get_or_404(ctx, ImportBatch, batch_id)
    unmapped = (
        qbo_service.unmapped_accounts(ctx.db, b) if b.status in ("pulled", "committed") else []
    )
    return batch_out(b) | {
        "checks": qbo_service.balance_checks(ctx.db, b),
        "unmapped_count": len(unmapped),
    }


@router.get("/batches/{batch_id}/lines")
def batch_lines(
    batch_id: str, ctx: TenantContext = Depends(tenant_context)
) -> list[dict[str, Any]]:
    b = get_or_404(ctx, ImportBatch, batch_id)
    q = (
        select(TbLine, Account)
        .join(Account, Account.id == TbLine.account_id)
        .where(TbLine.batch_id == b.id)
        .order_by(TbLine.as_of, Account.name)
    )
    return [
        {
            "as_of": t.as_of.isoformat(),
            "account": a.name,
            "account_id": str(a.id),
            "tax_category_code": a.tax_category_code,
            "debit": str(t.debit),
            "credit": str(t.credit),
        }
        for t, a in ctx.db.execute(q)
    ]


@router.post("/batches/{batch_id}/commit")
def commit(batch_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    b = get_or_404(ctx, ImportBatch, batch_id)
    if b.status != "pulled":
        raise HTTPException(409, f"Batch is {b.status}; only a pulled batch can be committed")
    unbalanced = [c for c in qbo_service.balance_checks(ctx.db, b) if not c["balanced"]]
    if unbalanced:
        raise HTTPException(409, "Trial balance does not balance: debits do not equal credits")
    unmapped = qbo_service.unmapped_accounts(ctx.db, b)
    if unmapped:
        raise HTTPException(409, f"{len(unmapped)} account(s) are not mapped to a tax category")
    b.status = "committed"
    b.committed_at = datetime.now(UTC)
    ctx.audit("import.commit", "import_batch", b.id, after={"hash": b.hash, "rows": b.row_count})
    return batch_out(b)


@router.delete("/batches/{batch_id}", status_code=204)
def discard_batch(batch_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    b = get_or_404(ctx, ImportBatch, batch_id)
    if b.status == "committed":
        raise HTTPException(409, "Committed books can't be discarded; load new books instead")
    if b.status == "queued":
        raise HTTPException(409, "This pull is still running")
    before = batch_out(b)
    lines = deletion.delete_batch(ctx.db, b)
    ctx.audit("import.discard", "import_batch", batch_id, before=before | {"lines": lines})


@router.get("/entities/{entity_id}/accounts")
def accounts(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    e = get_or_404(ctx, Entity, entity_id)
    return [
        account_out(a)
        for a in ctx.db.scalars(
            select(Account)
            .where(Account.entity_id == e.id)
            .order_by(Account.acct_type, Account.name)
        )
    ]


@router.put("/entities/{entity_id}/accounts/{account_id}")
def map_account(
    entity_id: str,
    account_id: str,
    body: MappingUpdate,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = get_or_404(ctx, Entity, entity_id)
    a = get_or_404(ctx, Account, account_id)
    if a.entity_id != e.id:
        raise HTTPException(404, "Not found")
    if (
        body.tax_category_code is not None
        and ctx.db.get(TaxCategory, body.tax_category_code) is None
    ):
        raise HTTPException(422, "Unknown tax category")
    before = account_out(a)
    a.tax_category_code = body.tax_category_code
    ctx.audit("account.map", "account", a.id, before, account_out(a))
    return account_out(a)


@router.post("/entities/{entity_id}/accounts/accept-suggestions")
def accept_suggestions(
    entity_id: str, body: BulkMapping, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, int]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = get_or_404(ctx, Entity, entity_id)
    n = 0
    if body.accept_suggestions:
        for a in ctx.db.scalars(
            select(Account).where(
                Account.entity_id == e.id,
                Account.tax_category_code.is_(None),
                Account.suggested_category_code.is_not(None),
            )
        ):
            a.tax_category_code = a.suggested_category_code
            n += 1
        ctx.audit("account.accept_suggestions", "entity", e.id, after={"mapped": n})
    return {"mapped": n}
