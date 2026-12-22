"""Build the projection grid for one plan and entity from the adopted (latest committed)
import batch. Values are computed on every read; nothing computed is stored."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Entity,
    ImportBatch,
    ManualAdjustment,
    Plan,
    ProjectionLine,
    TaxCategory,
    TbLine,
)
from app.services.periods import PlanPeriods, plan_periods
from ez_engine import ProjectionInput, compute_projection
from ez_engine.money import ZERO
from ez_engine.projections import METHOD_LABELS

PL_SECTIONS = ("income", "cogs", "expense", "other_income", "other_expense")
CREDIT_NATURAL = ("income", "other_income")


@dataclass
class Grid:
    batch: ImportBatch | None
    months_covered: int
    rows: list[dict[str, Any]]
    totals: dict[str, str]


def adopted_batch(
    db: Session, plan_id: uuid.UUID, entity_id: uuid.UUID, periods: PlanPeriods
) -> ImportBatch | None:
    """Latest committed batch for the plan's current periods. Books loaded for an earlier YTD
    date or fiscal year end are ignored, so they must be loaded again after a date change."""
    return db.scalars(
        select(ImportBatch)
        .where(
            ImportBatch.plan_id == plan_id,
            ImportBatch.entity_id == entity_id,
            ImportBatch.status == "committed",
            ImportBatch.as_of_py_fye == periods.py_end,
            ImportBatch.as_of_cy_ytd == periods.cy_ytd_end,
        )
        .order_by(ImportBatch.committed_at.desc())
    ).first()


def source_plan(db: Session, plan: Plan, entity: Entity) -> Plan:
    """The plan whose books and projections a plan uses for one entity.

    A family plan uses the company's own business tax plan for the same tax year when the
    company has one with committed books for that plan's dates (the newest such plan), so the
    company team owns the return projection and the family plan takes the K-1 from it.
    Otherwise, and always for the company's own plans, it is the plan itself.
    """
    if entity.tenant_id == plan.tenant_id:
        return plan
    for p in db.scalars(
        select(Plan)
        .where(
            Plan.tenant_id == entity.tenant_id,
            Plan.tax_year == plan.tax_year,
            Plan.status != "deleted",
        )
        .order_by(Plan.created_at.desc())
    ):
        try:
            periods = plan_periods(p.tax_year, entity.fye_month, p.ytd_period_end)
        except ValueError:
            continue
        if adopted_batch(db, p.id, entity.id, periods) is not None:
            return p
    return plan


def category_amounts(
    db: Session, batch: ImportBatch, cats: dict[str, TaxCategory]
) -> dict[str, dict[str, Decimal]]:
    """{category: {"py_full"|"py_ytd"|"cy_ytd": natural-sign amount}}"""
    which = {
        batch.as_of_py_fye: "py_full",
        batch.as_of_py_ytd: "py_ytd",
        batch.as_of_cy_ytd: "cy_ytd",
    }
    out: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    q = (
        select(TbLine.as_of, TbLine.debit, TbLine.credit, Account.tax_category_code)
        .join(Account, Account.id == TbLine.account_id)
        .where(TbLine.batch_id == batch.id)
    )
    for as_of, debit, credit, code in db.execute(q):
        if code is None or code not in cats or cats[code].pl_section not in PL_SECTIONS:
            continue
        col = which.get(as_of)
        if col is None:
            continue
        amt = (credit - debit) if cats[code].pl_section in CREDIT_NATURAL else (debit - credit)
        out[code][col] += amt
    return out


def build_grid(db: Session, plan: Plan, entity: Entity) -> Grid:
    periods = plan_periods(plan.tax_year, entity.fye_month, plan.ytd_period_end)
    cats = {c.code: c for c in db.scalars(select(TaxCategory)).all()}
    batch = adopted_batch(db, plan.id, entity.id, periods)
    amounts = category_amounts(db, batch, cats) if batch else {}
    lines = {
        pl.tax_category_code: pl
        for pl in db.scalars(
            select(ProjectionLine).where(
                ProjectionLine.plan_id == plan.id, ProjectionLine.entity_id == entity.id
            )
        )
    }
    adjs: dict[str, list[ManualAdjustment]] = defaultdict(list)
    for a in db.scalars(
        select(ManualAdjustment)
        .where(
            ManualAdjustment.plan_id == plan.id,
            ManualAdjustment.entity_id == entity.id,
            ManualAdjustment.target_kind == "projection",
        )
        .order_by(ManualAdjustment.created_at)
    ):
        if a.tax_category_code:
            adjs[a.tax_category_code].append(a)

    codes = set(amounts) | set(lines) | set(adjs)
    ordered = sorted(
        (c for c in codes if c in cats and cats[c].pl_section in PL_SECTIONS),
        key=lambda c: cats[c].sort_order,
    )
    rows: list[dict[str, Any]] = []
    for code in ordered:
        amt = amounts.get(code, {})
        pl = lines.get(code)
        method = pl.method if pl else "annualize"
        fixed = pl.fixed_monthly if pl else None
        cell_adjs = adjs.get(code, [])
        res = compute_projection(
            ProjectionInput(
                category_code=code,
                py_full=amt.get("py_full", ZERO),
                py_ytd=amt.get("py_ytd", ZERO),
                cy_ytd=amt.get("cy_ytd", ZERO),
                method=method if not (method == "fixed" and fixed is None) else "annualize",
                months_covered=periods.months_covered,
                fixed_monthly=fixed,
                adjustments=tuple(x.amount for x in cell_adjs),
            )
        )
        rows.append(
            {
                "tax_category_code": code,
                "name": cats[code].name,
                "pl_section": cats[code].pl_section,
                "m1_rule": cats[code].m1_rule,
                "py_actual": str(amt.get("py_full", ZERO)),
                "py_ytd": str(amt.get("py_ytd", ZERO)),
                "cy_ytd": str(amt.get("cy_ytd", ZERO)),
                "method": method,
                "method_label": METHOD_LABELS[method],
                "fixed_monthly": str(fixed) if fixed is not None else None,
                "remaining": str(res.remaining),
                "override": str(res.adjustment_total),
                "overridden": bool(cell_adjs),
                "adjustments": [
                    {
                        "id": str(x.id),
                        "amount": str(x.amount),
                        "reason": x.reason,
                        "category": x.category,
                        "source_note": x.source_note,
                        "created_by": x.created_by,
                    }
                    for x in cell_adjs
                ],
                "fy_projection": str(res.fy_projection),
                "flags": res.flags,
                "trace": [t.as_dict() for t in res.trace],
            }
        )
    income = sum(
        (Decimal(r["fy_projection"]) for r in rows if r["pl_section"] in CREDIT_NATURAL), ZERO
    )
    deductions = sum(
        (Decimal(r["fy_projection"]) for r in rows if r["pl_section"] not in CREDIT_NATURAL), ZERO
    )
    totals = {
        "income": str(income),
        "deductions": str(deductions),
        "book_net_income": str(income - deductions),
    }
    return Grid(batch=batch, months_covered=periods.months_covered, rows=rows, totals=totals)
