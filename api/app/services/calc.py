"""Run the engine for a plan: every entity return (1120-S, 1065, 1120), then every taxpayer's
1040 with K-1 flow. Corporate tax adds to the plan total; nothing flows from a 1120 to a 1040."""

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
    Form1065Input,
    Form1120Input,
    Form1120SInput,
    K1Income,
    OwnerShare,
    PLLine,
    compute_1040,
    compute_1065,
    compute_1120,
    compute_1120s,
)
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
    corporate_tax = ZERO
    for e in snapshot["entities"]:
        lines = tuple(
            PLLine(
                ln["code"],
                ln["name"],
                ln["pl_section"],
                ln["m1_rule"],
                Decimal(ln["fy_projection"]),
            )
            for ln in e["lines"]
        )
        owners = tuple(
            OwnerShare(o["taxpayer_id"], names.get(o["taxpayer_id"], ""), Decimal(o["profit_pct"]))
            for o in e["owners"]
        )
        base: dict[str, Any] = {
            "entity_id": e["id"],
            "name": e["name"],
            "return_form": e["return_form"],
        }
        form = e["return_form"]
        if form == "1120-S":
            s_res = compute_1120s(Form1120SInput(e["id"], e["name"], year, lines, owners), rates)
            out = base | {
                "book_income": str(s_res.book_income),
                "meals_nondeductible": str(s_res.meals_nondeductible),
                "entertainment_nondeductible": str(s_res.entertainment_nondeductible),
                "ordinary_business_income": str(s_res.ordinary_business_income),
                "k1s": [
                    {
                        "owner_id": k.owner_id,
                        "owner_name": k.owner_name,
                        "profit_pct": str(k.profit_pct),
                        "ordinary_income": str(k.ordinary_income),
                    }
                    for k in s_res.k1s
                ],
                "trace": [t.as_dict() for t in s_res.trace],
                "flags": list(s_res.flags),
            }
            for k in s_res.k1s:
                k1s_by_owner.setdefault(k.owner_id, []).append(
                    K1Income(e["id"], e["name"], k.ordinary_income)
                )
        elif form == "1065":
            p_res = compute_1065(Form1065Input(e["id"], e["name"], year, lines, owners), rates)
            out = base | {
                "book_income": str(p_res.book_income),
                "meals_nondeductible": str(p_res.meals_nondeductible),
                "entertainment_nondeductible": str(p_res.entertainment_nondeductible),
                "guaranteed_payments": str(p_res.guaranteed_payments),
                "ordinary_business_income": str(p_res.ordinary_business_income),
                "k1s": [
                    {
                        "owner_id": k.owner_id,
                        "owner_name": k.owner_name,
                        "profit_pct": str(k.profit_pct),
                        "ordinary_income": str(k.ordinary_income),
                        "guaranteed_payments": str(k.guaranteed_payments),
                        "se_earnings": str(k.se_earnings),
                    }
                    for k in p_res.k1s
                ],
                "trace": [t.as_dict() for t in p_res.trace],
                "flags": list(p_res.flags),
            }
            for pk in p_res.k1s:
                k1s_by_owner.setdefault(pk.owner_id, []).append(
                    K1Income(
                        e["id"],
                        e["name"],
                        pk.ordinary_income,
                        pk.guaranteed_payments,
                        pk.se_earnings,
                    )
                )
        elif form == "1120":
            c_res = compute_1120(Form1120Input(e["id"], e["name"], year, lines), rates)
            corporate_tax += c_res.income_tax
            out = base | {
                "book_income": str(c_res.book_income),
                "meals_nondeductible": str(c_res.meals_nondeductible),
                "entertainment_nondeductible": str(c_res.entertainment_nondeductible),
                "taxable_income": str(c_res.taxable_income),
                "income_tax": str(c_res.income_tax),
                "k1s": [],
                "trace": [t.as_dict() for t in c_res.trace],
                "flags": list(c_res.flags),
            }
        else:
            raise ValueError(f"unsupported return form {form}")
        if e["batch_id"] is None:
            out["flags"] = ["No committed books batch: projection is empty.", *out["flags"]]
        entity_results.append(out)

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
                "guaranteed_payments": str(r.guaranteed_payments),
                "se_tax": str(r.se_tax),
                "se_tax_deduction": str(r.se_tax_deduction),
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
    individual = sum((Decimal(t["total_federal_tax"]) for t in taxpayer_results), ZERO)
    return {
        "entities": entity_results,
        "taxpayers": taxpayer_results,
        "individual_federal_tax": str(individual),
        "corporate_federal_tax": str(corporate_tax),
        "projected_federal_tax": str(individual + corporate_tax),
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
