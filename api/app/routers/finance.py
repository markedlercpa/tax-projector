"""Accounting and finance: monthly books, month-end close, scorecard, 13-week cash, rolling QofE,
month-end reports and the quarterly board pack. Per client workspace and entity."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import delete, select

from app.finance_schemas import (
    AccountGroup,
    AdjustmentIn,
    AdjustmentPatch,
    CashModel,
    CashSources,
    CloseCreate,
    CloseTaskAction,
    CloseTaskIn,
    CloseTaskPatch,
    Commentary,
    FinImport,
    FinPull,
    MeasurableIn,
    MeasurablePatch,
    MeasurableValueIn,
    QofeSettings,
)
from app.jobs.queue import enqueue
from app.models import (
    Account,
    ClosePeriod,
    CloseTask,
    Entity,
    FinBalance,
    FinMeasurable,
    FinMeasurableValue,
    FinPeriod,
    QboConnection,
    QofeAdjustment,
)
from app.permissions import Action
from app.routers.common import get_or_404
from app.services import finance as fin
from app.tenancy import TenantContext, tenant_context
from ez_engine.finance import kpi
from ez_engine.finance.statements import month_end

router = APIRouter(prefix="/t/{tenant_id}/finance")


def _today() -> date:
    return fin.now().date()


def _entity(ctx: TenantContext, entity_id: str) -> Entity:
    return get_or_404(ctx, Entity, entity_id)


# Overview and books --------------------------------------------------------------------------


@router.get("/entities/{entity_id}")
def overview(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    e = _entity(ctx, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    closes = ctx.db.scalars(
        select(ClosePeriod)
        .where(ClosePeriod.entity_id == e.id)
        .order_by(ClosePeriod.period_end.desc())
    ).all()
    return {
        "entity": {
            "id": str(e.id),
            "name": e.legal_name,
            "fye_month": e.fye_month,
            "books_source": e.books_source,
        },
        "qbo_connected": bool(conn and conn.status == "connected"),
        "periods": [
            {
                "period_end": p.period_end.isoformat(),
                "source": p.source,
                "row_count": p.row_count,
                "loaded_at": p.loaded_at.isoformat(),
            }
            for p in fin.loaded_periods(ctx.db, e)
        ],
        "books": fin.settings(ctx.db, e, "books"),
        "closes": [close_out(ctx, c, with_tasks=False) for c in closes],
        "can_edit": ctx.can(Action.EDIT_PLAN_DATA),
        "can_close": ctx.can(Action.CLOSE_BOOKS),
    }


@router.post("/entities/{entity_id}/pull", status_code=202)
def pull(
    entity_id: str, body: FinPull, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    if conn is None or conn.status != "connected":
        raise HTTPException(409, "Connect QuickBooks for this entity first")
    b = fin.settings(ctx.db, e, "books")
    b["last_pull"] = {"at": fin.now().isoformat(), "status": "queued", "error": ""}
    fin.save_settings(ctx.db, e, "books", b, ctx.principal.oid)
    ctx.audit("finance.pull_queue", "entity", e.id, after={"through": body.through.isoformat()})
    ctx.db.commit()
    enqueue(
        "pull_finance",
        tenant_id=str(ctx.tenant_id),
        entity_id=str(e.id),
        through=body.through.isoformat(),
        months=body.months,
        basis=body.basis,
        actor=ctx.principal.oid,
    )
    return {"status": "queued"}


@router.post("/entities/{entity_id}/balances", status_code=201)
def import_balances(
    entity_id: str, body: FinImport, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    rows: list[dict[str, Any]] = [r.model_dump() for r in body.rows]
    if body.csv.strip():
        rows += fin.parse_tb_csv(body.csv)
    if not rows:
        raise HTTPException(422, "Add at least one row")
    p, errors = fin.import_period(ctx.db, e, body.period_end, rows, body.source, ctx.principal.oid)
    if errors:
        ctx.db.rollback()
        raise HTTPException(422, {"message": "Nothing was saved", "errors": errors[:50]})
    ctx.audit(
        "finance.import",
        "entity",
        e.id,
        after={"period_end": body.period_end.isoformat(), "rows": p.row_count},
    )
    ctx.db.commit()
    return {"period_end": p.period_end.isoformat(), "row_count": p.row_count}


@router.delete("/entities/{entity_id}/periods/{period_end}", status_code=204)
def delete_period(
    entity_id: str, period_end: date, ctx: TenantContext = Depends(tenant_context)
) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    ctx.db.execute(
        delete(FinBalance).where(FinBalance.entity_id == e.id, FinBalance.period_end == period_end)
    )
    ctx.db.execute(
        delete(FinPeriod).where(FinPeriod.entity_id == e.id, FinPeriod.period_end == period_end)
    )
    ctx.audit("finance.period_delete", "entity", e.id, after={"period_end": period_end.isoformat()})
    ctx.db.commit()


@router.get("/entities/{entity_id}/accounts")
def list_accounts(
    entity_id: str, ctx: TenantContext = Depends(tenant_context)
) -> list[dict[str, Any]]:
    return fin.account_rows(ctx.db, _entity(ctx, entity_id))


@router.patch("/entities/{entity_id}/accounts/{account_id}")
def set_group(
    entity_id: str,
    account_id: str,
    body: AccountGroup,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    a = get_or_404(ctx, Account, account_id)
    if a.entity_id != e.id:
        raise HTTPException(404, "Not found")
    before = a.fin_group
    a.fin_group = body.fin_group
    ctx.audit("finance.account_group", "account", a.id, {"fin_group": before}, body.model_dump())
    ctx.db.commit()
    return {"id": str(a.id), "fin_group": a.fin_group}


@router.get("/entities/{entity_id}/statements")
def statements(
    entity_id: str,
    end: date | None = None,
    months: int = Query(default=12, ge=1, le=36),
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    return fin.statements(ctx.db, _entity(ctx, entity_id), end, months)


@router.put("/entities/{entity_id}/commentary")
def commentary(
    entity_id: str, body: Commentary, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    b = fin.settings(ctx.db, e, "books")
    c = dict(b.get("commentary", {}))
    c[body.period_end.isoformat()] = body.text
    b["commentary"] = c
    fin.save_settings(ctx.db, e, "books", b, ctx.principal.oid)
    ctx.audit(
        "finance.commentary", "entity", e.id, after={"period_end": body.period_end.isoformat()}
    )
    ctx.db.commit()
    return {"period_end": body.period_end.isoformat(), "text": body.text}


# Close ---------------------------------------------------------------------------------------


def task_out(t: CloseTask, period_end: date, checks: dict[str, dict[str, str]]) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "position": t.position,
        "section": t.section,
        "title": t.title,
        "description": t.description,
        "due_day": t.due_day,
        "due_date": fin.business_day(period_end, t.due_day).isoformat(),
        "assignee": t.assignee,
        "reviewer": t.reviewer,
        "check_key": t.check_key,
        "check": checks.get(t.check_key) if t.check_key else None,
        "status": t.status,
        "prepared_by": t.prepared_by,
        "prepared_at": t.prepared_at.isoformat() if t.prepared_at else None,
        "reviewed_by": t.reviewed_by,
        "reviewed_at": t.reviewed_at.isoformat() if t.reviewed_at else None,
        "notes": t.notes,
    }


def close_out(ctx: TenantContext, c: ClosePeriod, with_tasks: bool = True) -> dict[str, Any]:
    tasks = fin.close_tasks(ctx.db, c)
    done = sum(1 for t in tasks if t.status in ("reviewed", "na"))
    prepared = sum(1 for t in tasks if t.status == "prepared")
    out: dict[str, Any] = {
        "id": str(c.id),
        "entity_id": str(c.entity_id),
        "period_end": c.period_end.isoformat(),
        "status": c.status,
        "closed_by": c.closed_by,
        "closed_at": c.closed_at.isoformat() if c.closed_at else None,
        "counts": {"total": len(tasks), "done": done, "prepared": prepared},
    }
    if with_tasks:
        e = ctx.db.get(Entity, c.entity_id)
        checks = fin.run_checks(ctx.db, e, c.period_end) if e else {}
        out["checks"] = checks
        out["tasks"] = [task_out(t, c.period_end, checks) for t in tasks]
        today = _today()
        out["overdue"] = sum(
            1
            for t in tasks
            if t.status not in ("reviewed", "na")
            and fin.business_day(c.period_end, t.due_day) < today
        )
    return out


def _open_close(ctx: TenantContext, close_id: str) -> ClosePeriod:
    c = get_or_404(ctx, ClosePeriod, close_id)
    if c.status == "closed":
        raise HTTPException(409, "This month is closed. Reopen it to make changes.")
    return c


@router.post("/entities/{entity_id}/close", status_code=201)
def create_close(
    entity_id: str, body: CloseCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    exists = ctx.db.scalars(
        select(ClosePeriod).where(
            ClosePeriod.entity_id == e.id, ClosePeriod.period_end == body.period_end
        )
    ).first()
    if exists is not None:
        raise HTTPException(409, "A close for this month already exists")
    c = fin.create_close(ctx.db, e, body.period_end, ctx.principal.oid)
    ctx.audit(
        "close.create", "close_period", c.id, after={"period_end": body.period_end.isoformat()}
    )
    ctx.db.commit()
    return close_out(ctx, c)


@router.get("/close/{close_id}")
def get_close(close_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return close_out(ctx, get_or_404(ctx, ClosePeriod, close_id))


@router.delete("/close/{close_id}", status_code=204)
def delete_close(close_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CLOSE_BOOKS)
    c = _open_close(ctx, close_id)
    ctx.audit("close.delete", "close_period", c.id, before={"period_end": c.period_end.isoformat()})
    ctx.db.delete(c)
    ctx.db.commit()


@router.post("/close/{close_id}/lock")
def lock_close(close_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CLOSE_BOOKS)
    c = _open_close(ctx, close_id)
    left = [t.title for t in fin.close_tasks(ctx.db, c) if t.status not in ("reviewed", "na")]
    if left:
        raise HTTPException(
            409,
            {
                "message": "Every task must be reviewed or marked not applicable first",
                "errors": left[:20],
            },
        )
    c.status = "closed"
    c.closed_by = ctx.principal.email or ctx.principal.oid
    c.closed_at = fin.now()
    ctx.audit("close.lock", "close_period", c.id, after={"period_end": c.period_end.isoformat()})
    ctx.db.commit()
    return close_out(ctx, c)


@router.post("/close/{close_id}/reopen")
def reopen_close(close_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CLOSE_BOOKS)
    c = get_or_404(ctx, ClosePeriod, close_id)
    c.status = "open"
    c.closed_by = ""
    c.closed_at = None
    ctx.audit("close.reopen", "close_period", c.id, after={"period_end": c.period_end.isoformat()})
    ctx.db.commit()
    return close_out(ctx, c)


@router.post("/close/{close_id}/tasks", status_code=201)
def add_task(
    close_id: str, body: CloseTaskIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    c = _open_close(ctx, close_id)
    pos = max((t.position for t in fin.close_tasks(ctx.db, c)), default=-1) + 1
    t = CloseTask(tenant_id=ctx.tenant_id, close_id=c.id, position=pos, **body.model_dump())
    ctx.db.add(t)
    ctx.db.flush()
    ctx.audit("close.task_add", "close_task", t.id, after=body.model_dump())
    ctx.db.commit()
    return close_out(ctx, c)


def _task(ctx: TenantContext, task_id: str) -> tuple[CloseTask, ClosePeriod]:
    t = get_or_404(ctx, CloseTask, task_id)
    c = _open_close(ctx, str(t.close_id))
    return t, c


@router.patch("/close-tasks/{task_id}")
def edit_task(
    task_id: str, body: CloseTaskPatch, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    t, c = _task(ctx, task_id)
    changes = body.model_dump(exclude_none=True)
    before = {k: getattr(t, k) for k in changes}
    for k, v in changes.items():
        setattr(t, k, v)
    ctx.audit("close.task_edit", "close_task", t.id, before, changes)
    ctx.db.commit()
    return close_out(ctx, c)


@router.delete("/close-tasks/{task_id}", status_code=204)
def delete_task(task_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    t, _ = _task(ctx, task_id)
    ctx.audit("close.task_delete", "close_task", t.id, before={"title": t.title})
    ctx.db.delete(t)
    ctx.db.commit()


@router.post("/close-tasks/{task_id}/action")
def task_action(
    task_id: str, body: CloseTaskAction, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    t, c = _task(ctx, task_id)
    who = ctx.principal.email or ctx.principal.oid
    before = {"status": t.status}
    if body.action == "start":
        t.status = "in_progress"
    elif body.action == "prepare":
        t.status = "prepared"
        t.prepared_by = who
        t.prepared_at = fin.now()
    elif body.action == "review":
        if t.status != "prepared":
            raise HTTPException(409, "Mark the task prepared before review")
        if t.prepared_by == who:
            raise HTTPException(409, "The reviewer must be someone other than the preparer")
        t.status = "reviewed"
        t.reviewed_by = who
        t.reviewed_at = fin.now()
    elif body.action == "na":
        t.status = "na"
        t.prepared_by = who
        t.prepared_at = fin.now()
    else:
        t.status = "open"
        t.prepared_by = t.reviewed_by = ""
        t.prepared_at = t.reviewed_at = None
    ctx.audit("close.task_" + body.action, "close_task", t.id, before, {"status": t.status})
    ctx.db.commit()
    return close_out(ctx, c)


# Scorecard -----------------------------------------------------------------------------------


@router.get("/metrics")
def metrics(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return fin.metric_catalog()


@router.get("/scorecard")
def get_scorecard(
    grain: str = Query(default="weekly", pattern="^(weekly|monthly)$"),
    entity_id: str | None = None,
    as_of: date | None = None,
    periods: int = Query(default=13, ge=1, le=26),
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    e = _entity(ctx, entity_id) if entity_id else None
    return fin.scorecard(ctx.db, ctx.tenant_id, e, grain, as_of or _today(), periods)


def _measurable(ctx: TenantContext, mid: str) -> FinMeasurable:
    return get_or_404(ctx, FinMeasurable, mid)


@router.post("/measurables", status_code=201)
def add_measurable(
    body: MeasurableIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    eid = None
    if body.entity_id:
        eid = _entity(ctx, body.entity_id).id
    if body.source == "auto":
        if eid is None:
            raise HTTPException(422, "Choose the entity whose books feed this measurable")
        if body.metric_key not in kpi.METRICS:
            raise HTTPException(422, "Choose a metric from the list")
        if body.grain != "monthly":
            body.grain = "monthly"
    m = FinMeasurable(
        tenant_id=ctx.tenant_id,
        entity_id=eid,
        title=body.title,
        owner=body.owner,
        source=body.source,
        metric_key=body.metric_key if body.source == "auto" else "",
        unit=kpi.METRICS[body.metric_key][0].unit
        if body.source == "auto" and body.unit == "number"
        else body.unit,
        goal=Decimal(body.goal) if body.goal else None,
        op=body.op,
        grain=body.grain,
        position=body.position,
    )
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("scorecard.add", "fin_measurable", m.id, after=body.model_dump())
    ctx.db.commit()
    return {"id": str(m.id)}


@router.patch("/measurables/{mid}")
def edit_measurable(
    mid: str, body: MeasurablePatch, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    m = _measurable(ctx, mid)
    changes = body.model_dump(exclude_none=True, exclude={"clear_goal", "goal"})
    for k, v in changes.items():
        setattr(m, k, v)
    if body.goal is not None:
        m.goal = Decimal(body.goal)
    if body.clear_goal:
        m.goal = None
    ctx.audit("scorecard.edit", "fin_measurable", m.id, after=body.model_dump(exclude_none=True))
    ctx.db.commit()
    return {"id": str(m.id)}


@router.delete("/measurables/{mid}", status_code=204)
def delete_measurable(mid: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    m = _measurable(ctx, mid)
    ctx.audit("scorecard.delete", "fin_measurable", m.id, before={"title": m.title})
    ctx.db.delete(m)
    ctx.db.commit()


@router.put("/measurables/{mid}/values/{period_end}")
def set_value(
    mid: str,
    period_end: date,
    body: MeasurableValueIn,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    m = _measurable(ctx, mid)
    if m.source != "manual":
        raise HTTPException(409, "This measurable comes from the books")
    v = ctx.db.scalars(
        select(FinMeasurableValue).where(
            FinMeasurableValue.measurable_id == m.id, FinMeasurableValue.period_end == period_end
        )
    ).first()
    if v is None:
        v = FinMeasurableValue(tenant_id=ctx.tenant_id, measurable_id=m.id, period_end=period_end)
        ctx.db.add(v)
    v.value = Decimal(body.value)
    v.note = body.note
    ctx.audit(
        "scorecard.value",
        "fin_measurable",
        m.id,
        after={"period_end": period_end.isoformat(), "value": body.value},
    )
    ctx.db.commit()
    return {"period_end": period_end.isoformat(), "value": body.value}


@router.delete("/measurables/{mid}/values/{period_end}", status_code=204)
def clear_value(mid: str, period_end: date, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    m = _measurable(ctx, mid)
    ctx.db.execute(
        delete(FinMeasurableValue).where(
            FinMeasurableValue.measurable_id == m.id, FinMeasurableValue.period_end == period_end
        )
    )
    ctx.audit(
        "scorecard.value_clear", "fin_measurable", m.id, after={"period_end": str(period_end)}
    )
    ctx.db.commit()


# 13-week cash --------------------------------------------------------------------------------


@router.get("/entities/{entity_id}/cash13")
def get_cash13(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return fin.cash13(ctx.db, _entity(ctx, entity_id), _today())


@router.put("/entities/{entity_id}/cash13")
def put_cash13(
    entity_id: str, body: CashModel, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    _validate_model(body.model)
    log = list(body.model.get("log") or [])[-200:]
    model = {**body.model, "log": log}
    fin.save_settings(ctx.db, e, "cash13", model, ctx.principal.oid)
    ctx.audit("cash13.save", "entity", e.id, after={"lines": len(model.get("lines") or [])})
    ctx.db.commit()
    return fin.cash13(ctx.db, e, _today())


def _validate_model(model: dict[str, Any]) -> None:
    from ez_engine.finance import cashflow13

    s = model.get("settings")
    if not isinstance(s, dict) or not s.get("as_of"):
        raise HTTPException(422, "The model needs settings with an as-of date")
    if not isinstance(model.get("lines", []), list):
        raise HTTPException(422, "lines must be a list")
    try:
        cashflow13.build(model, {})
    except (ValueError, TypeError, KeyError, ArithmeticError) as e:
        raise HTTPException(422, f"The model could not run: {e}"[:300]) from e


@router.put("/entities/{entity_id}/cash13/sources")
def put_sources(
    entity_id: str, body: CashSources, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    cur = fin.settings(ctx.db, e, "cash13_sources")
    errors: list[str] = []
    for key in ("ar", "ap", "billings"):
        items = getattr(body, key)
        if items is None:
            continue
        clean = []
        for i, it in enumerate(items, start=1):
            amt = str(it.get("amount", "")).replace(",", "").strip()
            try:
                Decimal(amt)
            except ArithmeticError:
                errors.append(f"{key.upper()} row {i}: amount must be a number")
                continue
            if not str(it.get("name", "")).strip():
                errors.append(f"{key.upper()} row {i}: name is required")
                continue
            row = {
                k: str(it.get(k, "") or "") for k in ("id", "type", "ref", "name", "due", "date")
            }
            row["amount"] = amt
            row["id"] = row["id"] or f"{key}-{i}"
            if key == "billings":
                row["autopay"] = bool(it.get("autopay"))  # type: ignore[assignment]
            clean.append(row)
        cur[key] = clean
    if errors:
        raise HTTPException(422, {"message": "Nothing was saved", "errors": errors[:50]})
    if body.as_of is not None:
        cur["as_of"] = body.as_of.isoformat()
    cur["source"] = "import"
    fin.save_settings(ctx.db, e, "cash13_sources", cur, ctx.principal.oid)
    ctx.audit(
        "cash13.sources",
        "entity",
        e.id,
        after={k: len(cur.get(k) or []) for k in ("ar", "ap", "billings")},
    )
    ctx.db.commit()
    return fin.cash13(ctx.db, e, _today())


# QofE, valuation and DSCR ----------------------------------------------------------------------


@router.get("/entities/{entity_id}/qofe")
def get_qofe(
    entity_id: str, as_of: date | None = None, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    return fin.qofe_view(ctx.db, _entity(ctx, entity_id), as_of)


@router.put("/entities/{entity_id}/qofe/settings")
def put_qofe_settings(
    entity_id: str, body: QofeSettings, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    if body.valuation is not None:
        fin.save_settings(ctx.db, e, "valuation", body.valuation.model_dump(), ctx.principal.oid)
    if body.dscr is not None:
        fin.save_settings(
            ctx.db, e, "dscr", body.dscr.model_dump(exclude_none=True), ctx.principal.oid
        )
    ctx.audit("qofe.settings", "entity", e.id, after=body.model_dump(exclude_none=True))
    ctx.db.commit()
    return fin.qofe_view(ctx.db, e, None)


@router.post("/entities/{entity_id}/qofe/adjustments", status_code=201)
def add_adjustment(
    entity_id: str, body: AdjustmentIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    e = _entity(ctx, entity_id)
    a = QofeAdjustment(
        tenant_id=ctx.tenant_id,
        entity_id=e.id,
        period_end=body.period_end,
        category=body.category,
        label=body.label,
        amount=Decimal(body.amount),
        support=body.support,
        created_by=ctx.principal.email or ctx.principal.oid,
    )
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("qofe.adjustment_add", "qofe_adjustment", a.id, after=body.model_dump(mode="json"))
    ctx.db.commit()
    return {"id": str(a.id)}


def _adj(ctx: TenantContext, entity_id: str, adj_id: str) -> QofeAdjustment:
    e = _entity(ctx, entity_id)
    a = get_or_404(ctx, QofeAdjustment, adj_id)
    if a.entity_id != e.id:
        raise HTTPException(404, "Not found")
    return a


@router.patch("/entities/{entity_id}/qofe/adjustments/{adj_id}")
def edit_adjustment(
    entity_id: str,
    adj_id: str,
    body: AdjustmentPatch,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = _adj(ctx, entity_id, adj_id)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(a, k, Decimal(v) if k == "amount" else v)
    ctx.audit("qofe.adjustment_edit", "qofe_adjustment", a.id, after=body.model_dump(mode="json"))
    ctx.db.commit()
    return {"id": str(a.id)}


@router.delete("/entities/{entity_id}/qofe/adjustments/{adj_id}", status_code=204)
def delete_adjustment(
    entity_id: str, adj_id: str, ctx: TenantContext = Depends(tenant_context)
) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = _adj(ctx, entity_id, adj_id)
    ctx.audit("qofe.adjustment_delete", "qofe_adjustment", a.id, before={"label": a.label})
    ctx.db.delete(a)
    ctx.db.commit()


# Reports -------------------------------------------------------------------------------------


@router.get("/entities/{entity_id}/reports/month-end")
def month_end_report(
    entity_id: str, period_end: date, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    try:
        return fin.month_end_report(ctx.db, _entity(ctx, entity_id), period_end)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/entities/{entity_id}/reports/month-end.html", response_class=HTMLResponse)
def month_end_html(
    entity_id: str, period_end: date, ctx: TenantContext = Depends(tenant_context)
) -> HTMLResponse:
    from app.pdf import render_finance_html

    data = month_end_report(entity_id, period_end, ctx)
    ctx.audit(
        "report.month_end", "entity", uuid.UUID(entity_id), after={"period_end": str(period_end)}
    )
    ctx.db.commit()
    return HTMLResponse(render_finance_html("month_end.html", data, _workspace_name(ctx)))


@router.get("/entities/{entity_id}/reports/board-pack")
def board_pack(
    entity_id: str, quarter_end: date, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    e = _entity(ctx, entity_id)
    if quarter_end != month_end(quarter_end.year, quarter_end.month):
        raise HTTPException(422, "Use a quarter-end date")
    if fin.quarter_end_for(quarter_end, e.fye_month) != quarter_end:
        raise HTTPException(422, "That date is not a fiscal quarter end for this entity")
    try:
        return fin.board_pack(ctx.db, e, quarter_end, _today())
    except LookupError as ex:
        raise HTTPException(404, str(ex)) from ex


@router.get("/entities/{entity_id}/reports/board-pack.html", response_class=HTMLResponse)
def board_pack_html(
    entity_id: str, quarter_end: date, ctx: TenantContext = Depends(tenant_context)
) -> HTMLResponse:
    from app.pdf import render_finance_html

    data = board_pack(entity_id, quarter_end, ctx)
    ctx.audit(
        "report.board_pack", "entity", uuid.UUID(entity_id), after={"quarter_end": str(quarter_end)}
    )
    ctx.db.commit()
    return HTMLResponse(render_finance_html("board_pack.html", data, _workspace_name(ctx)))


def _workspace_name(ctx: TenantContext) -> str:
    return ctx.tenant.name
