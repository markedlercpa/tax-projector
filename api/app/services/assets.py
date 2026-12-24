"""Fixed asset register: classes, records, engine conversion, CSV import and schedules."""

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AssetClassRow, Entity, FixedAsset
from ez_engine import Asset, AssetClass, RateTable, compute_depreciation, project_rates

HUNDRED = Decimal(100)


def load_classes(db: Session) -> dict[str, AssetClass]:
    return {
        r.key: AssetClass(
            r.key,
            r.label,
            r.recovery_years,
            r.method,
            r.convention,
            r.property_type,
            r.bonus_eligible,
            r.sec179_eligible,
            r.authority,
        )
        for r in db.scalars(select(AssetClassRow).order_by(AssetClassRow.sort_order))
    }


def class_out(r: AssetClassRow) -> dict[str, Any]:
    return {
        "key": r.key,
        "label": r.label,
        "recovery_years": format(r.recovery_years.normalize(), "f"),
        "method": r.method,
        "convention": r.convention,
        "property_type": r.property_type,
        "bonus_eligible": r.bonus_eligible,
        "sec179_eligible": r.sec179_eligible,
        "authority": r.authority,
        "verified": r.verified,
    }


def asset_out(a: FixedAsset) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "entity_id": str(a.entity_id),
        "description": a.description,
        "class_key": a.class_key,
        "cost": str(a.cost),
        "placed_in_service": a.placed_in_service.isoformat(),
        "sec179": str(a.sec179),
        "bonus_pct": None if a.bonus_pct is None else format(a.bonus_pct.normalize(), "f"),
        "bonus_elect_out": a.bonus_elect_out,
        "disposed_on": a.disposed_on.isoformat() if a.disposed_on else None,
        "sale_price": str(a.sale_price),
        "note": a.note,
        "book_method": a.book_method,
        "book_life_months": a.book_life_months,
    }


def snapshot_asset(a: FixedAsset) -> dict[str, Any]:
    d = asset_out(a)
    d.pop("note")
    d.pop("entity_id")
    d.pop("book_method")  # book depreciation is a compliance workpaper field, not a plan input
    d.pop("book_life_months")
    return d


def engine_asset(d: dict[str, Any]) -> Asset:
    """From a snapshot or API dict. bonus_pct is stored 0 to 100."""
    return Asset(
        id=d["id"],
        description=d["description"],
        class_key=d["class_key"],
        cost=Decimal(d["cost"]),
        placed_in_service=date.fromisoformat(d["placed_in_service"]),
        sec179=Decimal(d.get("sec179") or 0),
        bonus_pct=None if d.get("bonus_pct") is None else Decimal(d["bonus_pct"]) / HUNDRED,
        bonus_elect_out=bool(d.get("bonus_elect_out")),
        disposed_on=date.fromisoformat(d["disposed_on"]) if d.get("disposed_on") else None,
        sale_price=Decimal(d.get("sale_price") or 0),
    )


def class_snapshot(classes: dict[str, AssetClass]) -> dict[str, dict[str, Any]]:
    return {
        k: {
            "label": c.label,
            "recovery_years": str(c.recovery_years),
            "method": c.method,
            "convention": c.convention,
            "property_type": c.property_type,
            "bonus_eligible": c.bonus_eligible,
            "sec179_eligible": c.sec179_eligible,
            "authority": c.authority,
        }
        for k, c in classes.items()
    }


def classes_from_snapshot(d: dict[str, dict[str, Any]]) -> dict[str, AssetClass]:
    return {
        k: AssetClass(
            k,
            v["label"],
            Decimal(v["recovery_years"]),
            v["method"],
            v["convention"],
            v["property_type"],
            bool(v["bonus_eligible"]),
            bool(v["sec179_eligible"]),
            v["authority"],
        )
        for k, v in d.items()
    }


def validate(
    classes: dict[str, AssetClass],
    class_key: str,
    cost: Decimal,
    pis: date,
    sec179: Decimal,
    disposed_on: date | None,
) -> str | None:
    c = classes.get(class_key)
    if c is None:
        return f"Unknown asset class {class_key}."
    if sec179 > 0 and not c.sec179_eligible:
        return f"Sec. 179 is not allowed for {c.label}."
    if sec179 > cost:
        return "Sec. 179 cannot be more than cost."
    if disposed_on and disposed_on < pis:
        return "Disposal date is before the placed-in-service date."
    return None


# CSV import -------------------------------------------------------------------------------

HEADERS = {
    "description": ("description", "asset", "name", "asset description"),
    "class": ("class", "asset class", "class_key", "life", "recovery period", "category"),
    "cost": ("cost", "cost basis", "basis", "amount"),
    "placed_in_service": (
        "placed in service",
        "placed_in_service",
        "date in service",
        "in service",
    ),
    "sec179": ("sec179", "section 179", "179", "sec 179"),
    "bonus_pct": ("bonus_pct", "bonus %", "bonus percent", "bonus"),
    "disposed_on": ("disposed", "disposed_on", "disposal date", "date sold"),
    "sale_price": ("sale price", "sale_price", "proceeds", "amount realized"),
}


def _money(v: str) -> Decimal:
    v = v.strip().replace("$", "").replace(",", "")
    if v.startswith("(") and v.endswith(")"):
        v = "-" + v[1:-1]
    return Decimal(v) if v else Decimal(0)


def _date(v: str) -> date | None:
    v = v.strip()
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"date {v!r} is not YYYY-MM-DD or MM/DD/YYYY")


def _class_key(v: str, classes: dict[str, AssetClass]) -> str:
    raw = v.strip()
    low = raw.lower()
    if raw in classes:
        return raw
    for k, c in classes.items():
        if c.label.lower() == low:
            return k
    years = low.replace("-year", "").replace("year", "").replace("yr", "").strip()
    matches = [k for k, c in classes.items() if format(c.recovery_years.normalize(), "f") == years]
    if len(matches) == 1:
        return matches[0]
    if years == "15":
        return "land_imp_15"
    raise ValueError(f"class {raw!r} is not a class key, class name or a recovery period in years")


def parse_csv(text: str, classes: dict[str, AssetClass]) -> tuple[list[dict[str, Any]], list[str]]:
    reader = csv.reader(io.StringIO(text.strip()))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return [], ["The file is empty."]
    head = [h.strip().lower() for h in rows[0]]
    col: dict[str, int] = {}
    for field, names in HEADERS.items():
        for i, h in enumerate(head):
            if h in names:
                col[field] = i
                break
    missing = [f for f in ("description", "class", "cost", "placed_in_service") if f not in col]
    if missing:
        return [], [
            "Missing columns: "
            + ", ".join(missing)
            + ". Expected headers: description, class, cost, placed in service; optional: "
            "section 179, bonus %, disposed, sale price."
        ]
    out: list[dict[str, Any]] = []
    errors: list[str] = []
    for n, r in enumerate(rows[1:], start=2):

        def get(f: str, r: list[str] = r) -> str:
            i = col.get(f)
            return r[i] if i is not None and i < len(r) else ""

        try:
            key = _class_key(get("class"), classes)
            cost = _money(get("cost"))
            pis = _date(get("placed_in_service"))
            if pis is None:
                raise ValueError("placed in service date is required")
            s179 = _money(get("sec179"))
            bonus_raw = get("bonus_pct").strip().replace("%", "")
            bonus = Decimal(bonus_raw) if bonus_raw else None
            disposed = _date(get("disposed_on"))
            sale = _money(get("sale_price"))
            desc = get("description").strip()[:200]
            if not desc:
                raise ValueError("description is required")
            if cost < 0 or s179 < 0 or sale < 0:
                raise ValueError("amounts cannot be negative")
            if bonus is not None and not 0 <= bonus <= 100:
                raise ValueError("bonus % must be 0 to 100")
            err = validate(classes, key, cost, pis, s179, disposed)
            if err:
                raise ValueError(err)
        except (ValueError, InvalidOperation) as e:
            errors.append(f"Row {n}: {e}")
            continue
        out.append(
            {
                "description": desc,
                "class_key": key,
                "cost": cost,
                "placed_in_service": pis,
                "sec179": s179,
                "bonus_pct": bonus,
                "bonus_elect_out": False,
                "disposed_on": disposed,
                "sale_price": sale,
            }
        )
    return out, errors


# Schedules --------------------------------------------------------------------------------


def schedules(
    db: Session,
    rates: RateTable,
    classes: dict[str, AssetClass],
    first_year: int,
    years: int,
    index: Decimal = Decimal(0),
) -> dict[str, Any]:
    span = [first_year + k for k in range(years)]
    rt, notes = project_rates(rates, span, index)
    out: list[dict[str, Any]] = []
    for e in db.scalars(select(Entity).order_by(Entity.legal_name)):
        rows = list(
            db.scalars(
                select(FixedAsset)
                .where(FixedAsset.entity_id == e.id)
                .order_by(FixedAsset.placed_in_service, FixedAsset.description)
            )
        )
        assets = [engine_asset(snapshot_asset(a)) for a in rows]
        by_year = {}
        if assets:
            for y in span:
                by_year[str(y)] = compute_depreciation(assets, classes, y, rt).as_dict()
        out.append(
            {
                "entity_id": str(e.id),
                "name": e.legal_name,
                "return_form": e.return_form,
                "assets": [asset_out(a) for a in rows],
                "years": by_year,
            }
        )
    return {"years": span, "entities": out, "notes": notes}
