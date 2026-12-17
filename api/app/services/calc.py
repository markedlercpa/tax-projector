"""Run the engine for a plan: every 1120-S entity, then every taxpayer's 1040 with K-1 flow."""

import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CalcRun, Entity, ManualAdjustment, Ownership, Plan, Taxpayer
from app.services.projections import build_grid
from app.services.rates import load_rate_table
from ez_engine import (
    Form1040Input,
    Form1120SInput,
    OwnerShare,
    PLLine,
    compute_1040,
    compute_1120s,
)
from ez_engine.individual import K1Income
from ez_engine.money import ZERO


def build_snapshot(db: Session, plan: Plan) -> dict[str, Any]:
    entities = db.scalars(select(Entity).order_by(Entity.legal_name)).all()
    taxpayers = db.scalars(select(Taxpayer).order_by(Taxpayer.display_name)).all()
    owners = db.scalars(select(Ownership)).all()
    snap_entities = []
    for e in entities:
        grid = build_grid(db, plan, e)
        snap_entities.append(
            {
                "id": str(e.id),
                "name": e.legal_name,
                "return_form": e.return_form,
                "batch_id": str(grid.batch.id) if grid.batch else None,
                "months_covered": grid.months_covered,
                "lines": [
                    {
                        "code": r["tax_category_code"],
                        "name": r["name"],
                        "pl_section": r["pl_section"],
                        "m1_rule": r["m1_rule"],
                        "fy_projection": r["fy_projection"],
                    }
                    for r in grid.rows
                ],
                "owners": [
                    {"taxpayer_id": str(o.owner_taxpayer_id), "profit_pct": str(o.profit_pct)}
                    for o in owners
                    if o.owned_entity_id == e.id
                ],
            }
        )
    wages: dict[str, Decimal] = {}
    for a in db.scalars(
        select(ManualAdjustment).where(
            ManualAdjustment.plan_id == plan.id, ManualAdjustment.target_kind == "w2_wages"
        )
    ):
        k = str(a.taxpayer_id)
        wages[k] = wages.get(k, ZERO) + a.amount
    return {
        "plan_id": str(plan.id),
        "tax_year": plan.tax_year,
        "ytd_period_end": plan.ytd_period_end.isoformat(),
        "entities": snap_entities,
        "taxpayers": [
            {
                "id": str(t.id),
                "name": t.display_name,
                "filing_status": t.filing_status,
                "w2_wages": str(wages.get(str(t.id), ZERO)),
            }
            for t in taxpayers
        ],
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def compute(db: Session, snapshot: dict[str, Any]) -> dict[str, Any]:
    year = int(snapshot["tax_year"])
    rates = load_rate_table(db, year)
    names = {t["id"]: t["name"] for t in snapshot["taxpayers"]}
    entity_results = []
    k1s_by_owner: dict[str, list[K1Income]] = {}
    for e in snapshot["entities"]:
        if e["return_form"] != "1120-S":
            continue
        res = compute_1120s(
            Form1120SInput(
                entity_id=e["id"],
                entity_name=e["name"],
                tax_year=year,
                lines=tuple(
                    PLLine(
                        ln["code"],
                        ln["name"],
                        ln["pl_section"],
                        ln["m1_rule"],
                        Decimal(ln["fy_projection"]),
                    )
                    for ln in e["lines"]
                ),
                owners=tuple(
                    OwnerShare(
                        o["taxpayer_id"], names.get(o["taxpayer_id"], ""), Decimal(o["profit_pct"])
                    )
                    for o in e["owners"]
                ),
            ),
            rates,
        )
        flags = list(res.flags)
        if e["batch_id"] is None:
            flags.insert(0, "No committed books batch: projection is empty.")
        entity_results.append(
            {
                "entity_id": e["id"],
                "name": e["name"],
                "return_form": e["return_form"],
                "book_income": str(res.book_income),
                "meals_nondeductible": str(res.meals_nondeductible),
                "entertainment_nondeductible": str(res.entertainment_nondeductible),
                "ordinary_business_income": str(res.ordinary_business_income),
                "k1s": [
                    {
                        "owner_id": k.owner_id,
                        "owner_name": k.owner_name,
                        "profit_pct": str(k.profit_pct),
                        "ordinary_income": str(k.ordinary_income),
                    }
                    for k in res.k1s
                ],
                "trace": [t.as_dict() for t in res.trace],
                "flags": flags,
            }
        )
        for k in res.k1s:
            k1s_by_owner.setdefault(k.owner_id, []).append(
                K1Income(e["id"], e["name"], k.ordinary_income)
            )

    taxpayer_results = []
    for t in snapshot["taxpayers"]:
        r = compute_1040(
            Form1040Input(
                taxpayer_id=t["id"],
                taxpayer_name=t["name"],
                tax_year=year,
                filing_status=t["filing_status"],
                w2_wages=Decimal(t["w2_wages"]),
                k1s=tuple(k1s_by_owner.get(t["id"], [])),
            ),
            rates,
        )
        taxpayer_results.append(
            {
                "taxpayer_id": t["id"],
                "name": t["name"],
                "filing_status": t["filing_status"],
                "w2_wages": t["w2_wages"],
                "k1_income": str(
                    sum((k.ordinary_income for k in k1s_by_owner.get(t["id"], [])), ZERO)
                ),
                "agi": str(r.agi),
                "standard_deduction": str(r.standard_deduction),
                "qbi_deduction": str(r.qbi_deduction),
                "taxable_income": str(r.taxable_income),
                "income_tax": str(r.income_tax),
                "total_federal_tax": str(r.total_federal_tax),
                "trace": [x.as_dict() for x in r.trace],
                "flags": r.flags,
                "checks": r.checks,
            }
        )
    total = sum((Decimal(t["total_federal_tax"]) for t in taxpayer_results), ZERO)
    return {
        "entities": entity_results,
        "taxpayers": taxpayer_results,
        "projected_federal_tax": str(total),
        "rates_verified": rates.verified,
    }


def run(db: Session, plan: Plan, user_oid: str, tenant_id: uuid.UUID) -> CalcRun:
    snap = build_snapshot(db, plan)
    results = compute(db, snap)
    cr = CalcRun(
        tenant_id=tenant_id,
        plan_id=plan.id,
        snapshot_hash=snapshot_hash(snap),
        snapshot=snap,
        results=results,
        rates_verified=bool(results["rates_verified"]),
        created_by=user_oid,
    )
    db.add(cr)
    db.flush()
    return cr
