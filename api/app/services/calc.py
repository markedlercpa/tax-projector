"""Run the engine for a plan: the whole ownership structure (entities owning entities, people
owning entities), every entity return bottom up, then every person's 1040 and resident state
return. Also the what-if scenarios: officer compensation levels for an S corporation and
entity choice (sole proprietorship or partnership, S corporation, C corporation)."""

import copy
import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CalcRun,
    Entity,
    FixedAsset,
    ManualAdjustment,
    OutsideOwner,
    Ownership,
    Plan,
    PlanInput,
    Taxpayer,
    owner_kind,
)
from app.services.assets import (
    class_snapshot,
    classes_from_snapshot,
    engine_asset,
    load_classes,
    snapshot_asset,
)
from app.services.projections import build_grid, source_plan
from app.services.rates import load_rate_table
from ez_engine import (
    PlanEntity,
    PlanOwnership,
    PlanTaxpayer,
    PLLine,
    RateTable,
    compute_plan,
    plan_result_dict,
)
from ez_engine import PlanInput as EnginePlan
from ez_engine.money import ZERO, cents

OFFICER = "EXP_OFFICER_COMP"
PAYROLL_TAX = "EXP_TAXES_LICENSES"


def _inputs(rows: list[PlanInput]) -> dict[str, Any]:
    tp: dict[str, dict[str, str]] = {}
    ent: dict[str, dict[str, str]] = {}
    own: dict[str, dict[str, dict[str, str]]] = {}
    for r in rows:
        v = str(r.amount)
        if r.scope == "taxpayer":
            tp.setdefault(str(r.taxpayer_id), {})[r.key] = v
        elif r.scope == "entity":
            ent.setdefault(str(r.entity_id), {})[r.key] = v
        else:
            own.setdefault(str(r.taxpayer_id), {}).setdefault(str(r.entity_id), {})[r.key] = v
    return {"taxpayer": tp, "entity": ent, "owner": own}


def build_snapshot(db: Session, plan: Plan) -> dict[str, Any]:
    entities = db.scalars(select(Entity).order_by(Entity.legal_name)).all()
    taxpayers = db.scalars(select(Taxpayer).order_by(Taxpayer.display_name)).all()
    owners = db.scalars(select(Ownership)).all()
    outside = {x.id: x for x in db.scalars(select(OutsideOwner))}
    inputs = _inputs(list(db.scalars(select(PlanInput).where(PlanInput.plan_id == plan.id))))
    assets: dict[str, list[dict[str, Any]]] = {}
    for fa in db.scalars(
        select(FixedAsset).order_by(FixedAsset.placed_in_service, FixedAsset.description)
    ):
        assets.setdefault(str(fa.entity_id), []).append(snapshot_asset(fa))
    snap_entities = []
    for e in entities:
        src = source_plan(db, plan, e)
        grid = build_grid(db, src, e)
        ent_inputs = inputs["entity"].get(str(e.id), {})
        if src.id != plan.id:
            ent_inputs = _inputs(
                list(
                    db.scalars(
                        select(PlanInput).where(
                            PlanInput.plan_id == src.id,
                            PlanInput.scope == "entity",
                            PlanInput.entity_id == e.id,
                        )
                    )
                )
            )["entity"].get(str(e.id), {})
        snap_entities.append(
            {
                "id": str(e.id),
                "name": e.legal_name,
                "return_form": e.return_form,
                "state": e.state,
                "sstb": e.sstb,
                "ptet_elected": e.ptet_elected,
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
                "inputs": ent_inputs,
                "assets": assets.get(str(e.id), []),
            }
            | ({"source_plan_id": str(src.id)} if src.id != plan.id else {})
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
        "asset_classes": class_snapshot(load_classes(db)) if assets else {},
        "taxpayers": [
            {
                "id": str(t.id),
                "name": t.display_name,
                "filing_status": t.filing_status,
                "state": t.state,
                "w2_wages": str(wages.get(str(t.id), ZERO)),
                "inputs": inputs["taxpayer"].get(str(t.id), {}),
                "owner_inputs": inputs["owner"].get(str(t.id), {}),
            }
            for t in taxpayers
        ],
        "ownership": [
            {
                "owner_id": str(o.owner_taxpayer_id or o.owner_entity_id or o.owner_outside_id),
                "owner_kind": owner_kind(o),
                "owned_id": str(o.owned_entity_id),
                "profit_pct": str(o.profit_pct),
                "material_participation": o.material_participation,
                "limited_partner": o.limited_partner,
            }
            | (
                {
                    "owner_type": outside[o.owner_outside_id].owner_type,
                    "owner_name": outside[o.owner_outside_id].name,
                }
                if o.owner_outside_id
                else {}
            )
            for o in sorted(owners, key=lambda o: str(o.id))
        ],
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def _dec(d: dict[str, str]) -> dict[str, Decimal]:
    return {k: Decimal(v) for k, v in d.items()}


def engine_input(snapshot: dict[str, Any]) -> EnginePlan:
    return EnginePlan(
        tax_year=int(snapshot["tax_year"]),
        entities=tuple(
            PlanEntity(
                id=e["id"],
                name=e["name"],
                return_form=e["return_form"],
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
                state=e.get("state", ""),
                sstb=bool(e.get("sstb")),
                ptet_elected=bool(e.get("ptet_elected")),
                inputs=_dec(e.get("inputs", {})),
                has_books=e["batch_id"] is not None,
                assets=tuple(engine_asset(a) for a in e.get("assets", [])),
            )
            for e in snapshot["entities"]
        ),
        taxpayers=tuple(
            PlanTaxpayer(
                id=t["id"],
                name=t["name"],
                filing_status=t["filing_status"],
                w2_wages=Decimal(t["w2_wages"]),
                state=t.get("state", ""),
                inputs=_dec(t.get("inputs", {})),
                owner_inputs={k: _dec(v) for k, v in t.get("owner_inputs", {}).items()},
            )
            for t in snapshot["taxpayers"]
        ),
        ownership=tuple(
            PlanOwnership(
                o["owner_id"],
                o["owner_kind"],
                o["owned_id"],
                Decimal(o["profit_pct"]),
                bool(o["material_participation"]),
                bool(o["limited_partner"]),
                o.get("owner_type", ""),
                o.get("owner_name", ""),
            )
            for o in snapshot["ownership"]
        ),
        asset_classes=classes_from_snapshot(snapshot.get("asset_classes", {})),
    )


def compute_with(
    rates: RateTable, snapshot: dict[str, Any], marginal: bool = True
) -> dict[str, Any]:
    pr = compute_plan(engine_input(snapshot), rates, marginal=marginal)
    out: dict[str, Any] = plan_result_dict(pr, rates.verified)
    names = (
        {o["owner_id"]: o.get("owner_name", "") for o in snapshot["ownership"]}
        | {e["id"]: e["name"] for e in snapshot["entities"]}
        | {t["id"]: t["name"] for t in snapshot["taxpayers"]}
    )
    tps = {t["id"]: t for t in snapshot["taxpayers"]}
    for e in out["entities"]:
        for k in e["k1s"]:
            k["owner_name"] = names.get(k["owner_id"], "")
    for t in out["taxpayers"]:
        src = tps[t["taxpayer_id"]]
        t["name"] = src["name"]
        t["filing_status"] = src["filing_status"]
        t["state"] = src.get("state", "")
    return out


def compute(db: Session, snapshot: dict[str, Any]) -> dict[str, Any]:
    return compute_with(load_rate_table(db, int(snapshot["tax_year"])), snapshot)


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


# Scenarios -----------------------------------------------------------------------------


def _entity(snap: dict[str, Any], entity_id: str) -> dict[str, Any]:
    for e in snap["entities"]:
        if e["id"] == entity_id:
            return e  # type: ignore[no-any-return]
    raise KeyError(entity_id)


def _line_total(e: dict[str, Any], code: str) -> Decimal:
    return sum((Decimal(ln["fy_projection"]) for ln in e["lines"] if ln["code"] == code), ZERO)


def _add_to_line(e: dict[str, Any], code: str, delta: Decimal, name: str) -> None:
    for ln in e["lines"]:
        if ln["code"] == code:
            ln["fy_projection"] = str(cents(Decimal(ln["fy_projection"]) + delta))
            return
    e["lines"].append(
        {
            "code": code,
            "name": name,
            "pl_section": "expense",
            "m1_rule": "none",
            "fy_projection": str(cents(delta)),
        }
    )


def _fica(rates: RateTable, year: int, wages: Decimal) -> Decimal:
    """One side of Social Security and Medicare on one person's wages."""
    ss, _ = rates.rate(year, "fica_ss_rate")
    med, _ = rates.rate(year, "fica_medicare_rate")
    base, _ = rates.amount(year, "ss_wage_base")
    w = max(wages, ZERO)
    return cents(min(w, base) * ss + w * med)


def _direct_owners(snap: dict[str, Any], entity_id: str) -> list[tuple[str, Decimal]]:
    return [
        (o["owner_id"], Decimal(o["profit_pct"]))
        for o in snap["ownership"]
        if o["owned_id"] == entity_id and o["owner_kind"] == "taxpayer"
    ]


def _set_officer_comp(
    rates: RateTable, snap: dict[str, Any], entity_id: str, amount: Decimal
) -> tuple[Decimal, list[str]]:
    """Set officer pay, move the change to the individual owners' W-2 wages by ownership and
    book the employer payroll tax change. Returns the payroll tax change (both halves)."""
    year = int(snap["tax_year"])
    e = _entity(snap, entity_id)
    notes: list[str] = []
    delta = cents(amount - _line_total(e, OFFICER))
    owners = _direct_owners(snap, entity_id)
    if not owners:
        notes.append("No individual owners: wages are not moved to a 1040.")
    payroll_change = ZERO
    tps = {t["id"]: t for t in snap["taxpayers"]}
    for oid, pct in owners:
        t = tps[oid]
        old = Decimal(t["w2_wages"])
        new = cents(max(old + delta * pct / Decimal(100), ZERO))
        side = _fica(rates, year, new) - _fica(rates, year, old)
        payroll_change += side * 2
        _add_to_line(e, PAYROLL_TAX, side, "Taxes and licenses")
        t["w2_wages"] = str(new)
    _add_to_line(e, OFFICER, delta, "Compensation of officers")
    notes.append(
        "Officer pay is split among individual owners by ownership; each owner's other W-2 "
        "wages share the Social Security wage base."
    )
    return cents(payroll_change), notes


def comp_scenarios(
    db: Session, plan: Plan, entity_id: str, amounts: list[Decimal]
) -> dict[str, Any]:
    base_snap = build_snapshot(db, plan)
    rates = load_rate_table(db, plan.tax_year)
    e = _entity(base_snap, entity_id)
    if e["return_form"] != "1120-S":
        raise ValueError("Compensation scenarios apply to S corporations.")
    current = _line_total(e, OFFICER)
    rows = []
    notes: list[str] = []
    levels = [current, *[a for a in amounts if a != current]]
    for amt in levels:
        snap = copy.deepcopy(base_snap)
        payroll, notes = _set_officer_comp(rates, snap, entity_id, amt)
        res = compute_with(rates, snap, marginal=False)
        total = Decimal(res["projected_total_tax"])
        rows.append(
            {
                "officer_comp": str(cents(amt)),
                "income_tax": str(total),
                "payroll_tax_change": str(payroll),
                "total": str(cents(total + payroll)),
                "is_current": amt == current,
            }
        )
    base_total = Decimal(str(rows[0]["total"]))
    for r in rows:
        r["vs_current"] = str(cents(Decimal(str(r["total"])) - base_total))
    return {
        "entity_id": entity_id,
        "entity_name": e["name"],
        "rows": rows,
        "notes": [
            *notes,
            "Income tax is the whole plan: federal and state, entity and individual. Payroll "
            "tax change counts both the employer and employee halves.",
            "Reasonable compensation is a facts-and-circumstances test (Rev. Rul. 74-44; "
            "Watson v. U.S., 668 F.3d 1008 (8th Cir. 2012)). The lowest-tax level is not a "
            "recommendation; document the basis for the amount chosen.",
        ],
        "rates_verified": rates.verified,
    }


def _qsbs(rates: RateTable, snap: dict[str, Any], e: dict[str, Any], year: int) -> dict[str, Any]:
    limit, la = rates.amount(year, "qsbs_gross_assets_limit")
    cap, ca = rates.amount(year, "qsbs_exclusion_cap")
    tiers = rates.brackets(year, "qsbs_exclusion_pct", "")
    gross = e.get("inputs", {}).get("qsbs_gross_assets")
    owners = []
    tps = {t["id"]: t for t in snap["taxpayers"]}
    for oid, _pct in _direct_owners(snap, e["id"]):
        years = tps[oid].get("owner_inputs", {}).get(e["id"], {}).get("qsbs_years_held")
        pct = ZERO
        if years is not None:
            for b in tiers:
                if Decimal(years) >= b.floor:
                    pct = b.rate
        owners.append(
            {
                "owner": tps[oid]["name"],
                "years_held": years,
                "exclusion_pct": str(pct) if years is not None else None,
            }
        )
    checks = [
        "Original issue stock acquired for money, property or services (Sec. 1202(c)(1)(B)).",
        "Active business: at least 80% of assets used in a qualified trade (Sec. 1202(e)(1)).",
    ]
    if e.get("sstb"):
        checks.append(
            "This entity is marked as a specified service business; most service fields are "
            "not a qualified trade or business (Sec. 1202(e)(3))."
        )
    return {
        "gross_assets": gross,
        "gross_assets_limit": str(limit),
        "gross_assets_ok": None if gross is None else Decimal(gross) <= limit,
        "exclusion_cap": str(cap),
        "tiers": [{"years": str(b.floor), "pct": str(b.rate)} for b in tiers],
        "owners": owners,
        "checks": checks,
        "authority": f"{la}; {ca}; {tiers[0].authority}",
    }


def entity_scenarios(
    db: Session,
    plan: Plan,
    entity_id: str,
    officer_comp: Decimal | None,
    dividends: Decimal | None,
) -> dict[str, Any]:
    base_snap = build_snapshot(db, plan)
    rates = load_rate_table(db, plan.tax_year)
    year = plan.tax_year
    e = _entity(base_snap, entity_id)
    if e["return_form"] == "Disregarded":
        raise ValueError("Compare entity choice on the entity this one reports through.")
    owners = [o for o in base_snap["ownership"] if o["owned_id"] == entity_id]
    single_person = len(owners) == 1 and owners[0]["owner_kind"] == "taxpayer"
    pass_form = "Schedule C" if single_person else "1065"
    rows: list[dict[str, Any]] = []
    qsbs = None
    for form in (pass_form, "1120-S", "1120"):
        snap = copy.deepcopy(base_snap)
        se = _entity(snap, entity_id)
        se["return_form"] = form
        notes: list[str] = []
        payroll = ZERO
        if form in ("Schedule C", "1065"):
            if _line_total(se, OFFICER):
                payroll, _ = _set_officer_comp(rates, snap, entity_id, ZERO)
                notes.append(
                    "Officer pay is removed: partners and sole proprietors are not employees "
                    "(Rev. Rul. 69-184)."
                )
        elif officer_comp is not None:
            payroll, n = _set_officer_comp(rates, snap, entity_id, officer_comp)
            notes.extend(n)
        if form == "1120":
            inputs = se.setdefault("inputs", {})
            if dividends is not None:
                inputs["dividends_paid"] = str(dividends)
            qsbs = _qsbs(rates, snap, se, year)
        try:
            res = compute_with(rates, snap, marginal=False)
        except ValueError as ex:
            rows.append({"return_form": form, "error": str(ex)})
            continue
        total = Decimal(res["projected_total_tax"])
        ent_res = next(x for x in res["entities"] if x["entity_id"] == entity_id)
        rows.append(
            {
                "return_form": form,
                "is_current": form == e["return_form"],
                "individual_tax": str(
                    cents(
                        Decimal(res["individual_federal_tax"])
                        + Decimal(res["individual_state_tax"])
                    )
                ),
                "entity_tax": str(
                    cents(Decimal(res["corporate_federal_tax"]) + Decimal(res["entity_state_tax"]))
                ),
                "payroll_tax_change": str(payroll),
                "total": str(cents(total + payroll)),
                "flags": ent_res["flags"],
                "notes": notes,
            }
        )
    return {
        "entity_id": entity_id,
        "entity_name": e["name"],
        "rows": rows,
        "qsbs": qsbs,
        "notes": [
            "Totals are this year's federal and state income tax for the whole plan plus the "
            "change in payroll tax. Conversion costs, built-in gains tax (Sec. 1374), tax on a "
            "later sale or liquidation and the second tax on C corporation earnings paid out "
            "later are not included.",
            "S corporation results use the officer pay entered, or the current projection.",
        ],
        "rates_verified": rates.verified,
    }
