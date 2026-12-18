"""Run the multi-year projector for a plan from the saved settings."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MultiYearProjection, Plan
from app.services.calc import build_snapshot, engine_input, snapshot_hash
from app.services.rates import load_rate_table
from ez_engine import ExitInput, Growth, MultiYearInput, compute_multiyear

HUNDRED = Decimal(100)


def default_settings(plan: Plan) -> dict[str, Any]:
    return {
        "years": 5,
        "growth": [{"revenue_pct": "0", "expense_pct": "0", "wage_pct": "0"} for _ in range(4)],
        "entity_growth": [],
        "rate_index_pct": "0",
        "exit": None,
    }


def get_row(db: Session, plan: Plan) -> MultiYearProjection | None:
    return db.scalars(
        select(MultiYearProjection).where(MultiYearProjection.plan_id == plan.id)
    ).first()


def _growth(g: dict[str, str]) -> Growth:
    return Growth(
        revenue=Decimal(g.get("revenue_pct") or "0") / HUNDRED,
        expense=Decimal(g.get("expense_pct") or "0") / HUNDRED,
        wages=Decimal(g.get("wage_pct") or "0") / HUNDRED,
    )


def _opt(v: str | None) -> Decimal | None:
    return None if v in (None, "") else Decimal(v)


def run(db: Session, plan: Plan, settings: dict[str, Any]) -> tuple[dict[str, Any], str]:
    snap = build_snapshot(db, plan)
    names = {e["id"]: e["name"] for e in snap["entities"]} | {
        t["id"]: t["name"] for t in snap["taxpayers"]
    }
    years = int(settings.get("years", 5))
    ex = settings.get("exit") or None
    exit_in = None
    if ex and ex.get("enabled"):
        if ex["entity_id"] not in names:
            raise ValueError("The exit entity is not in this client.")
        exit_in = ExitInput(
            year=int(ex["year"]),
            entity_id=ex["entity_id"],
            kind=ex.get("kind", "stock"),
            price=Decimal(ex.get("price") or "0"),
            selling_costs=Decimal(ex.get("selling_costs") or "0"),
            equipment_value=_opt(ex.get("equipment_value")),
            real_property_value=_opt(ex.get("real_property_value")),
            other_asset_basis=Decimal(ex.get("other_asset_basis") or "0"),
            apply_qsbs=bool(ex.get("apply_qsbs")),
        )
    mi = MultiYearInput(
        base=engine_input(snap),
        years=years,
        growth=tuple(_growth(g) for g in settings.get("growth", [])),
        entity_growth={
            eg["entity_id"]: tuple(_growth(g) for g in eg.get("years", []))
            for eg in settings.get("entity_growth", [])
            if eg.get("years")
        },
        rate_index=Decimal(settings.get("rate_index_pct") or "0") / HUNDRED,
        exit=exit_in,
    )
    rates = load_rate_table(db, plan.tax_year, all_years=True)
    out = compute_multiyear(mi, rates).as_dict()
    out["names"] = names
    out["rates_verified"] = load_rate_table(db, plan.tax_year).verified
    out["computed_at"] = datetime.now(UTC).isoformat()
    return out, snapshot_hash(snap)
