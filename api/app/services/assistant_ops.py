"""The changes the plan assistant can propose, one entry per planning action.

Each op has an input model (the tool schema is built from it), the permission it needs, a
describe step that checks ids and writes the before and after lines the user reviews, and an
apply step that calls the same router function the screens use.

A proposal holds a list of ops applied in order in one savepoint. An op that creates a record
can carry a ref; later ops in the same proposal point at it with "ref:<name>" in an id field.
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.models import (
    Account,
    AssetClassRow,
    Entity,
    FixedAsset,
    ImportBatch,
    ManualAdjustment,
    OutsideOwner,
    Ownership,
    Plan,
    PlanInput,
    TaxCategory,
    Taxpayer,
)
from app.permissions import Action
from app.schemas import (
    AdjustmentCreate,
    AdjustmentUpdate,
    AssetCreate,
    AssetUpdate,
    BooksSource,
    BulkMapping,
    EntityCreate,
    EntityUpdate,
    FilingStatus,
    MappingUpdate,
    MultiYearSettings,
    OutsideOwnerCreate,
    OutsideOwnerUpdate,
    OutsideType,
    OwnershipCreate,
    OwnershipUpdate,
    PlanInputsUpdate,
    PlanUpdate,
    ProjectionUpdate,
    ReturnForm,
    State,
    TaxpayerCreate,
    TaxpayerUpdate,
    TbEntry,
)
from app.tenancy import TenantContext
from ez_engine.catalog import BY_KEY

REF = re.compile(r"^ref:([A-Za-z0-9_-]{1,40})$")


class OpError(Exception):
    """A proposal that cannot be made as written; the message goes back to the model."""


class _A(BaseModel):
    model_config = ConfigDict(extra="forbid")


Line = dict[str, Any]
Names = dict[str, str]  # ref -> display name of the record that op will create


# Input models -------------------------------------------------------------------------------

_Id = Field(description='Id from a read tool, or "ref:<name>" of a record added earlier here.')


class AddEntity(_A):
    legal_name: str = Field(min_length=1, max_length=200)
    return_form: ReturnForm = "1120-S"
    fye_month: int = Field(default=12, ge=1, le=12)
    books_source: BooksSource = "manual"
    state: State = ""
    sstb: bool = False
    ptet_elected: bool = False


class UpdEntity(_A):
    entity_id: str = _Id
    legal_name: str | None = Field(default=None, min_length=1, max_length=200)
    return_form: ReturnForm | None = None
    fye_month: int | None = Field(default=None, ge=1, le=12)
    books_source: BooksSource | None = None
    state: State | None = None
    sstb: bool | None = None
    ptet_elected: bool | None = None


class AddPerson(_A):
    display_name: str = Field(min_length=1, max_length=200)
    filing_status: FilingStatus = "mfj"
    state: State = ""


class UpdPerson(_A):
    taxpayer_id: str = _Id
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    filing_status: FilingStatus | None = None
    state: State | None = None


class AddOutside(_A):
    name: str = Field(min_length=1, max_length=200)
    owner_type: OutsideType = "other"
    note: str = Field(default="", max_length=500)


class UpdOutside(_A):
    outside_owner_id: str = _Id
    name: str | None = Field(default=None, min_length=1, max_length=200)
    owner_type: OutsideType | None = None
    note: str | None = Field(default=None, max_length=500)


class OutsideRef(_A):
    outside_owner_id: str = _Id


class AddShare(_A):
    owner_taxpayer_id: str | None = None
    owner_entity_id: str | None = None
    owner_outside_id: str | None = None
    owned_entity_id: str = _Id
    profit_pct: str = Field(description='Percent 0 to 100 as a string, e.g. "40".')
    material_participation: bool = True
    limited_partner: bool = False


class UpdShare(_A):
    ownership_id: str = _Id
    profit_pct: str | None = None
    material_participation: bool | None = None
    limited_partner: bool | None = None


class ShareRef(_A):
    ownership_id: str = _Id


class EntityRef(_A):
    entity_id: str = _Id


class UpdPlan(_A):
    ytd_period_end: date | None = Field(default=None, description="Books through, YYYY-MM-DD.")
    basis: Literal["Accrual", "Cash"] | None = None


class InputValue(_A):
    scope: Literal["taxpayer", "entity", "owner"]
    taxpayer_id: str | None = None
    entity_id: str | None = None
    key: str
    amount: str | None = Field(description="Decimal string; null removes the value.")
    note: str = Field(default="", max_length=500)


class SetInputs(_A):
    values: list[InputValue] = Field(min_length=1, max_length=100)


class Method(_A):
    entity_id: str = _Id
    tax_category_code: str
    method: Literal["annualize", "py_seasonality", "fixed", "hold_at_py"]
    fixed_monthly: str | None = None


class AddOverride(_A):
    target_kind: Literal["projection", "w2_wages"]
    entity_id: str | None = None
    tax_category_code: str | None = None
    taxpayer_id: str | None = None
    amount: str
    reason: str = Field(min_length=1, max_length=1000)
    category: Literal["Assumption", "Estimate", "Known event"] = "Assumption"
    source_note: str = Field(default="", max_length=500)


class UpdOverride(_A):
    override_id: str = _Id
    amount: str | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=1000)
    category: Literal["Assumption", "Estimate", "Known event"] | None = None
    source_note: str | None = Field(default=None, max_length=500)


class OverrideRef(_A):
    override_id: str = _Id


class TbSide(_A):
    debit: str = "0"
    credit: str = "0"


class TbRow(_A):
    account: str = Field(min_length=1, max_length=200)
    acct_type: str = Field(default="", max_length=60)
    py_fye: TbSide = Field(default_factory=TbSide, description="Prior year at year end.")
    py_ytd: TbSide = Field(default_factory=TbSide, description="Prior year to the same date.")
    cy_ytd: TbSide = Field(default_factory=TbSide, description="Current year to date.")


class EnterTb(_A):
    entity_id: str = _Id
    file_name: str = Field(default="", max_length=200, description="Attached file it came from.")
    rows: list[TbRow] = Field(min_length=1, max_length=2000)


class MapAccount(_A):
    entity_id: str = _Id
    account_id: str = _Id
    tax_category_code: str | None


class BatchRef(_A):
    batch_id: str = _Id


class NoArgs(_A):
    pass


class AddAsset(_A):
    entity_id: str = _Id
    description: str = Field(min_length=1, max_length=200)
    class_key: str = Field(description="Asset class key; see get_fixed_assets classes.")
    cost: str
    placed_in_service: date
    sec179: str = "0"
    bonus_pct: str | None = Field(
        default=None, description="0 to 100; leave out to use the rate table for the year."
    )
    bonus_elect_out: bool = False
    disposed_on: date | None = None
    sale_price: str = "0"
    note: str = ""


class UpdAsset(_A):
    asset_id: str = _Id
    description: str | None = None
    class_key: str | None = None
    cost: str | None = None
    placed_in_service: date | None = None
    sec179: str | None = None
    bonus_pct: str | None = None
    clear_bonus_pct: bool | None = None
    bonus_elect_out: bool | None = None
    disposed_on: date | None = None
    clear_disposal: bool | None = None
    sale_price: str | None = None
    note: str | None = None


class AssetRef(_A):
    asset_id: str = _Id


class SetMultiYear(MultiYearSettings, _A):
    """The whole projector setup (it replaces the saved settings)."""


# Helpers ------------------------------------------------------------------------------------


def _get(ctx: TenantContext, model: Any, id_: str | None, names: Names) -> tuple[Any, str]:
    """(record or None when it is a ref, display name). Errors on an unknown id."""
    if not id_:
        raise OpError(f"Missing {model.__tablename__} id")
    m = REF.match(id_)
    if m:
        if m.group(1) not in names:
            raise OpError(f'Unknown ref "{id_}": add the record earlier in this proposal')
        return None, names[m.group(1)]
    try:
        obj = ctx.db.get(model, uuid.UUID(id_))
    except ValueError:
        obj = None
    from app.routers.common import COMPANY_ROWS

    tid = getattr(obj, "tenant_id", None)
    ok = ctx.readable(tid) if model.__name__ in COMPANY_ROWS else tid == ctx.tenant_id
    if obj is None or not ok:
        raise OpError(f"No such {model.__tablename__} id {id_} in this client")
    return obj, _display(obj)


def _display(obj: Any) -> str:
    for attr in ("legal_name", "display_name", "name", "description"):
        v = getattr(obj, attr, None)
        if v:
            return str(v)
    return str(obj.id)


def _category(ctx: TenantContext, code: str | None) -> str:
    cat = ctx.db.get(TaxCategory, code or "")
    if cat is None:
        raise OpError(f"Unknown tax category code {code}; see get_tax_categories")
    return str(cat.name)


def _fields(a: BaseModel, *skip: str) -> dict[str, Any]:
    return a.model_dump(exclude=set(skip), exclude_none=True, mode="json")


def _diff(label: str, obj: Any, fields: dict[str, Any]) -> list[Line]:
    if not fields:
        raise OpError("Nothing to change")
    return [
        {
            "label": f"{label}: {k.replace('_', ' ')}",
            "before": None if obj is None else str(getattr(obj, k, "")),
            "after": str(v),
        }
        for k, v in fields.items()
    ]


def _added(label: str, fields: dict[str, Any]) -> list[Line]:
    shown = ", ".join(
        f"{k.replace('_', ' ')} {v}" for k, v in fields.items() if v not in ("", None)
    )
    return [{"label": label, "before": None, "after": shown or "added"}]


def _owner(ctx: TenantContext, a: AddShare | Ownership, names: Names) -> str:
    if a.owner_taxpayer_id:
        return _get(ctx, Taxpayer, str(a.owner_taxpayer_id), names)[1]
    if a.owner_outside_id:
        return _get(ctx, OutsideOwner, str(a.owner_outside_id), names)[1]
    if a.owner_entity_id:
        return _get(ctx, Entity, str(a.owner_entity_id), names)[1]
    raise OpError("Choose one owner: owner_taxpayer_id, owner_entity_id or owner_outside_id")


# Describe -----------------------------------------------------------------------------------


def _class(ctx: TenantContext, key: str | None) -> None:
    if key is not None and ctx.db.get(AssetClassRow, key) is None:
        raise OpError(f"Unknown asset class {key}; see get_fixed_assets classes")


def _d_add_asset(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    _, ent = _get(ctx, Entity, a.entity_id, names)
    _class(ctx, a.class_key)
    return _added(f"Add asset {a.description} to {ent}", _fields(a, "entity_id", "description"))


def _d_upd_asset(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _get(ctx, FixedAsset, a.asset_id, names)
    _class(ctx, a.class_key)
    return _diff(nm, obj, _fields(a, "asset_id"))


def _d_del_asset(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _get(ctx, FixedAsset, a.asset_id, names)
    return [{"label": f"Remove asset {nm}", "before": str(getattr(obj, "cost", "")), "after": None}]


def _d_multiyear(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    lines: list[Line] = [
        {"label": "Multi-year: years", "before": None, "after": str(a.years)},
        {
            "label": "Multi-year: growth by year (revenue / expense / wages %)",
            "before": None,
            "after": "; ".join(f"{g.revenue_pct}/{g.expense_pct}/{g.wage_pct}" for g in a.growth)
            or "none",
        },
        {"label": "Multi-year: rate index %", "before": None, "after": a.rate_index_pct},
    ]
    ex = a.exit
    if ex and ex.enabled:
        _, ent = _get(ctx, Entity, ex.entity_id, names)
        if not plan.tax_year <= ex.year < plan.tax_year + a.years:
            raise OpError("The exit year must be one of the projected years")
        lines.append(
            {
                "label": "Multi-year: exit",
                "before": None,
                "after": f"{ex.kind} sale of {ent} in {ex.year} for {ex.price} "
                f"(selling costs {ex.selling_costs})",
            }
        )
    else:
        lines.append({"label": "Multi-year: exit", "before": None, "after": "none"})
    return lines


def _d_run_multiyear(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return [{"label": "Run the multi-year projection", "before": None, "after": "run"}]


def _d_add_entity(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return _added(f"Add entity {a.legal_name}", _fields(a, "legal_name"))


def _d_upd_entity(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _get(ctx, Entity, a.entity_id, names)
    return _diff(nm, obj, _fields(a, "entity_id"))


def _d_add_person(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return _added(f"Add person {a.display_name}", _fields(a, "display_name"))


def _d_upd_person(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _get(ctx, Taxpayer, a.taxpayer_id, names)
    return _diff(nm, obj, _fields(a, "taxpayer_id"))


def _d_add_outside(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return _added(f"Add outside owner {a.name}", _fields(a, "name"))


def _d_upd_outside(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _get(ctx, OutsideOwner, a.outside_owner_id, names)
    return _diff(nm, obj, _fields(a, "outside_owner_id"))


def _d_del_outside(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    _obj, nm = _get(ctx, OutsideOwner, a.outside_owner_id, names)
    return [{"label": f"Delete outside owner {nm} and its shares", "before": nm, "after": None}]


def _d_add_share(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    owner = _owner(ctx, a, names)
    owned = _get(ctx, Entity, a.owned_entity_id, names)[1]
    extra = "" if a.material_participation else ", passive"
    extra += ", limited partner" if a.limited_partner else ""
    return [{"label": f"{owner} owns {owned}", "before": None, "after": f"{a.profit_pct}%{extra}"}]


def _share(ctx: TenantContext, id_: str, names: Names) -> tuple[Ownership | None, str]:
    obj, _nm = _get(ctx, Ownership, id_, names)
    if obj is None:
        return None, names[REF.match(id_).group(1)]  # type: ignore[union-attr]
    owned = _get(ctx, Entity, str(obj.owned_entity_id), names)[1]
    return obj, f"{_owner(ctx, obj, names)} in {owned}"


def _d_upd_share(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _share(ctx, a.ownership_id, names)
    return _diff(nm, obj, _fields(a, "ownership_id"))


def _d_del_share(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _share(ctx, a.ownership_id, names)
    before = f"{obj.profit_pct}%" if obj else None
    return [{"label": f"Remove share: {nm}", "before": before, "after": None}]


def _d_fill_other(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    nm = _get(ctx, Entity, a.entity_id, names)[1]
    return [
        {
            "label": f"{nm}: give the unassigned percent to Other owners (not modeled)",
            "before": None,
            "after": "fills to 100%",
        }
    ]


def _d_upd_plan(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return _diff(f"Plan {plan.tax_year}", plan, _fields(a))


def _d_set_inputs(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    lines = []
    for v in a.values:
        d = BY_KEY.get((v.scope, v.key))
        if d is None:
            raise OpError(f"Unknown input {v.scope}.{v.key}; see get_planning_inputs")
        if v.scope in ("taxpayer", "owner") and not v.taxpayer_id:
            raise OpError(f"{v.key} needs taxpayer_id")
        if v.scope in ("entity", "owner") and not v.entity_id:
            raise OpError(f"{v.key} needs entity_id")
        who = []
        before = None
        tp = _get(ctx, Taxpayer, v.taxpayer_id, names) if v.taxpayer_id else (None, "")
        en = _get(ctx, Entity, v.entity_id, names) if v.entity_id else (None, "")
        who = [n for n in (tp[1], en[1]) if n]
        if not (v.taxpayer_id and tp[0] is None) and not (v.entity_id and en[0] is None):
            row = ctx.db.scalars(
                select(PlanInput).where(
                    PlanInput.plan_id == plan.id,
                    PlanInput.scope == v.scope,
                    PlanInput.key == v.key,
                    PlanInput.taxpayer_id == tp[0].id
                    if tp[0] is not None
                    else PlanInput.taxpayer_id.is_(None),
                    PlanInput.entity_id == en[0].id
                    if en[0] is not None
                    else PlanInput.entity_id.is_(None),
                )
            ).first()
            before = str(row.amount) if row else None
        lines.append(
            {"label": f"{' / '.join(who)}: {d.label}", "before": before, "after": v.amount}
        )
    return lines


def _d_method(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    nm = _get(ctx, Entity, a.entity_id, names)[1]
    cat = _category(ctx, a.tax_category_code)
    if a.method == "fixed" and not a.fixed_monthly:
        raise OpError("method fixed needs fixed_monthly")
    after = a.method + (f" {a.fixed_monthly}/month" if a.fixed_monthly else "")
    return [{"label": f"{nm}: {cat} projection method", "before": None, "after": after}]


def _d_add_override(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    if a.target_kind == "projection":
        nm = _get(ctx, Entity, a.entity_id, names)[1]
        label = f"{nm}: override {_category(ctx, a.tax_category_code)}"
    else:
        label = f"{_get(ctx, Taxpayer, a.taxpayer_id, names)[1]}: add W-2 wages"
    return [{"label": label, "before": None, "after": f"{a.amount} ({a.reason})"}]


def _override(ctx: TenantContext, id_: str, names: Names) -> tuple[Any, str]:
    obj, _nm = _get(ctx, ManualAdjustment, id_, names)
    if obj is None:
        return None, names[REF.match(id_).group(1)]  # type: ignore[union-attr]
    return obj, f"Override ({obj.reason})"


def _d_upd_override(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _override(ctx, a.override_id, names)
    return _diff(nm, obj, _fields(a, "override_id"))


def _d_del_override(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    obj, nm = _override(ctx, a.override_id, names)
    return [{"label": f"Remove {nm}", "before": str(obj.amount) if obj else None, "after": None}]


def _d_enter_tb(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    nm = _get(ctx, Entity, a.entity_id, names)[1]
    src = f" from {a.file_name}" if a.file_name else ""
    lines = [
        {
            "label": f"{nm}: load trial balance{src}",
            "before": None,
            "after": f"{len(a.rows)} accounts, waiting for review and commit",
        }
    ]
    for r in a.rows[:12]:
        cy = r.cy_ytd
        amt = f"Dr {cy.debit}" if cy.debit not in ("0", "0.00", "") else f"Cr {cy.credit}"
        lines.append({"label": f"  {r.account}", "before": None, "after": f"current YTD {amt}"})
    if len(a.rows) > 12:
        lines.append(
            {"label": f"  and {len(a.rows) - 12} more accounts", "before": None, "after": None}
        )
    return lines


def _d_map(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    ent, nm = _get(ctx, Entity, a.entity_id, names)
    acct, an = _get(ctx, Account, a.account_id, names)
    if ent is not None and acct is not None and acct.entity_id != ent.id:
        raise OpError(f"Account {a.account_id} is not on {nm}")
    after = _category(ctx, a.tax_category_code) if a.tax_category_code else "unmapped"
    before = None
    if acct is not None and acct.tax_category_code:
        before = _category(ctx, acct.tax_category_code)
    return [{"label": f"{nm}: map {an}", "before": before, "after": after}]


def _d_accept(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    nm = _get(ctx, Entity, a.entity_id, names)[1]
    return [{"label": f"{nm}: accept suggested account mappings", "before": None, "after": None}]


def _batch(ctx: TenantContext, id_: str, names: Names) -> tuple[Any, str]:
    obj, _nm = _get(ctx, ImportBatch, id_, names)
    if obj is None:
        return None, names[REF.match(id_).group(1)]  # type: ignore[union-attr]
    ent = ctx.db.get(Entity, obj.entity_id)
    return obj, f"{ent.legal_name if ent else 'Entity'} books ({obj.source}, {obj.status})"


def _d_commit(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    _obj, nm = _batch(ctx, a.batch_id, names)
    return [{"label": f"Commit {nm}", "before": None, "after": "committed"}]


def _d_discard(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    _obj, nm = _batch(ctx, a.batch_id, names)
    return [{"label": f"Discard {nm}", "before": None, "after": None}]


def _d_calc(ctx: TenantContext, plan: Plan, a: Any, names: Names) -> list[Line]:
    return [{"label": "Run the calculation", "before": None, "after": None}]


# Apply --------------------------------------------------------------------------------------


def _ws() -> Any:
    from app.routers import workspace

    return workspace


def _pl() -> Any:
    from app.routers import plan

    return plan


def _bk() -> Any:
    from app.routers import books

    return books


def _a_add_entity(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().add_entity(EntityCreate.model_validate(a), ctx)


def _a_upd_entity(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    eid = a.pop("entity_id")
    return _ws().update_entity(eid, EntityUpdate.model_validate(a), ctx)


def _person_type(a: dict[str, Any]) -> dict[str, Any]:
    if "filing_status" in a:
        a["type"] = "couple" if a["filing_status"] == "mfj" else "individual"
    return a


def _a_add_person(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    a.setdefault("filing_status", "mfj")
    return _ws().add_taxpayer(TaxpayerCreate.model_validate(_person_type(a)), ctx)


def _a_upd_person(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    tid = a.pop("taxpayer_id")
    return _ws().update_taxpayer(tid, TaxpayerUpdate.model_validate(_person_type(a)), ctx)


def _a_add_outside(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().add_outside_owner(OutsideOwnerCreate.model_validate(a), ctx)


def _a_upd_outside(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    oid = a.pop("outside_owner_id")
    return _ws().update_outside_owner(oid, OutsideOwnerUpdate.model_validate(a), ctx)


def _a_del_outside(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().delete_outside_owner(a["outside_owner_id"], ctx)


def _a_add_share(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().add_ownership(OwnershipCreate.model_validate(a), ctx)


def _a_upd_share(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    oid = a.pop("ownership_id")
    return _ws().update_ownership(oid, OwnershipUpdate.model_validate(a), ctx)


def _a_del_share(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().remove_ownership(a["ownership_id"], ctx)


def _a_fill_other(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().fill_other_owners(a["entity_id"], ctx)


def _a_upd_plan(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _ws().update_plan(str(plan.id), PlanUpdate.model_validate(a), ctx)


def _a_set_inputs(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _pl().set_plan_inputs(str(plan.id), PlanInputsUpdate.model_validate(a), ctx)


def _a_method(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    eid, code = a.pop("entity_id"), a.pop("tax_category_code")
    _pl().set_method(str(plan.id), eid, code, ProjectionUpdate.model_validate(a), ctx)
    return {"ok": True}


def _a_add_override(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _pl().add_adjustment(str(plan.id), AdjustmentCreate.model_validate(a), ctx)


def _a_upd_override(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    oid = a.pop("override_id")
    return _pl().update_adjustment(str(plan.id), oid, AdjustmentUpdate.model_validate(a), ctx)


def _a_del_override(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _pl().delete_adjustment(str(plan.id), a["override_id"], ctx)


def _a_enter_tb(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    eid = a.pop("entity_id")
    body = TbEntry.model_validate({"source": "import" if a.get("file_name") else "manual", **a})
    return _bk().enter_tb(str(plan.id), eid, body, ctx)


def _a_map(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    body = MappingUpdate(tax_category_code=a["tax_category_code"])
    return _bk().map_account(a["entity_id"], a["account_id"], body, ctx)


def _a_accept(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _bk().accept_suggestions(a["entity_id"], BulkMapping(), ctx)


def _a_commit(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _bk().commit(a["batch_id"], ctx)


def _a_discard(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _bk().discard_batch(a["batch_id"], ctx)


def _a_calc(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    r = _pl().calculate(str(plan.id), ctx)
    return {"calc_run_id": r["id"]}


def _as() -> Any:
    from app.routers import assets

    return assets


def _a_add_asset(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    eid = a.pop("entity_id")
    return _as().add_asset(eid, AssetCreate.model_validate(a), ctx)


def _a_upd_asset(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    aid = a.pop("asset_id")
    return _as().update_asset(aid, AssetUpdate.model_validate(a), ctx)


def _a_del_asset(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _as().delete_asset(a["asset_id"], ctx)


def _a_multiyear(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    return _as().save_multiyear(str(plan.id), MultiYearSettings.model_validate(a), ctx)


def _a_run_multiyear(ctx: TenantContext, plan: Plan, a: dict[str, Any]) -> Any:
    r = _as().run_multiyear(str(plan.id), ctx)
    return {"total_tax": r["result"]["total_tax"]}


# Registry -----------------------------------------------------------------------------------

Describe = Callable[[TenantContext, Plan, Any, Names], list[Line]]
Apply = Callable[[TenantContext, Plan, dict[str, Any]], Any]


@dataclass(frozen=True)
class Op:
    name: str
    help: str
    model: type[_A]
    action: Action
    describe: Describe
    apply: Apply
    creates: str = ""  # field of the new record shown as its name, when the op adds one


W, P = Action.CREATE_WORKSPACE, Action.EDIT_PLAN_DATA

OPS: dict[str, Op] = {
    o.name: o
    for o in [
        Op("add_entity", "Add an entity (books_source manual unless told otherwise).",
           AddEntity, W, _d_add_entity, _a_add_entity, "legal_name"),
        Op("update_entity", "Change an entity's name, return form, FYE month, books source, "
           "state, SSTB flag or PTET election.", UpdEntity, W, _d_upd_entity, _a_upd_entity),
        Op("add_person", "Add a person filing a 1040 (mfj means a couple).",
           AddPerson, W, _d_add_person, _a_add_person, "display_name"),
        Op("update_person", "Change a person's name, filing status or resident state.",
           UpdPerson, W, _d_upd_person, _a_upd_person),
        Op("add_outside_owner", "Add an owner outside the plan (an investor such as another "
           "company). Its share stops at the K-1 or dividend.",
           AddOutside, W, _d_add_outside, _a_add_outside, "name"),
        Op("update_outside_owner", "Change an outside owner's name, type or note.",
           UpdOutside, W, _d_upd_outside, _a_upd_outside),
        Op("delete_outside_owner", "Delete an outside owner and its shares.",
           OutsideRef, W, _d_del_outside, _a_del_outside),
        Op("add_ownership", "Add a share: exactly one of owner_taxpayer_id, owner_entity_id, "
           "owner_outside_id owns owned_entity_id.", AddShare, W, _d_add_share, _a_add_share,
           "-share"),
        Op("update_ownership", "Change a share's percent, material participation or limited "
           "partner flag.", UpdShare, W, _d_upd_share, _a_upd_share),
        Op("delete_ownership", "Remove a share.", ShareRef, W, _d_del_share, _a_del_share),
        Op("fill_other_owners", "Give an entity's unassigned percent to the shared 'Other "
           "owners (not modeled)' outside owner.", EntityRef, W, _d_fill_other, _a_fill_other),
        Op("update_plan", "Change the plan's books-through date or accounting basis.",
           UpdPlan, W, _d_upd_plan, _a_upd_plan),
        Op("set_inputs", "Set planning input values (see get_planning_inputs). scope taxpayer "
           "needs taxpayer_id, entity needs entity_id, owner needs both; amount null removes.",
           SetInputs, P, _d_set_inputs, _a_set_inputs),
        Op("projection_method", "Set one entity tax category's projection method: annualize, "
           "py_seasonality, fixed (with fixed_monthly) or hold_at_py.",
           Method, P, _d_method, _a_method),
        Op("add_override", "Add a manual override: projection adds an amount to one entity tax "
           "category; w2_wages adds W-2 wages for a person. Needs a reason.",
           AddOverride, P, _d_add_override, _a_add_override, "-override"),
        Op("update_override", "Change an override's amount, reason, category or source note.",
           UpdOverride, P, _d_upd_override, _a_upd_override),
        Op("delete_override", "Remove an override.", OverrideRef, P, _d_del_override,
           _a_del_override),
        Op("enter_trial_balance", "Load a trial balance for an entity whose books are imported "
           "or entered (not QuickBooks): one row per account with debit and credit for prior "
           "year end, prior year to date and current year to date. Creates books waiting for "
           "mapping and commit.", EnterTb, P, _d_enter_tb, _a_enter_tb, "-books"),
        Op("map_account", "Map one account to a tax category (null unmaps).",
           MapAccount, P, _d_map, _a_map),
        Op("accept_mapping_suggestions", "Accept every suggested mapping for unmapped accounts "
           "of an entity.", EntityRef, P, _d_accept, _a_accept),
        Op("commit_books", "Commit loaded books (they must balance and be fully mapped).",
           BatchRef, P, _d_commit, _a_commit),
        Op("discard_books", "Discard loaded books that are not committed.",
           BatchRef, P, _d_discard, _a_discard),
        Op("add_asset", "Add a fixed asset to an entity's register (cost, class key, "
           "placed-in-service date; optional Sec. 179, bonus percent or election out, "
           "disposal date and sale price).", AddAsset, P, _d_add_asset, _a_add_asset,
           "description"),
        Op("update_asset", "Change a fixed asset. clear_bonus_pct returns to the rate table "
           "bonus; clear_disposal removes a disposal.", UpdAsset, P, _d_upd_asset,
           _a_upd_asset),
        Op("delete_asset", "Remove a fixed asset from the register.", AssetRef, P,
           _d_del_asset, _a_del_asset),
        Op("set_multiyear", "Replace the multi-year projector setup: years (2-10, default "
           "5), growth per year after the plan year (percent), optional per-entity growth, "
           "rate index percent, and an optional exit (enabled, year, entity_id, kind asset or "
           "stock, price, selling costs, equipment and real property values, other asset "
           "basis, apply_qsbs).", SetMultiYear, P, _d_multiyear, _a_multiyear),
        Op("run_multiyear", "Run the multi-year projection. Put it after set_multiyear.",
           NoArgs, P, _d_run_multiyear, _a_run_multiyear),
        Op("run_calculation", "Run the plan calculation. Put it last.",
           NoArgs, P, _d_calc, _a_calc),
    ]
}  # fmt: skip


def resolve(v: Any, made: dict[str, str]) -> Any:
    """Replace "ref:<name>" strings with the ids created earlier in the proposal."""
    if isinstance(v, dict):
        return {k: resolve(x, made) for k, x in v.items()}
    if isinstance(v, list):
        return [resolve(x, made) for x in v]
    if isinstance(v, str):
        m = REF.match(v)
        if m:
            if m.group(1) not in made:
                raise HTTPException(422, f'Unknown ref "{v}"')
            return made[m.group(1)]
    return v


def describe(
    ctx: TenantContext, plan: Plan, changes: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[Line]]:
    """Validate every change. Returns (stored ops, review lines)."""
    names: Names = {}
    ops: list[dict[str, Any]] = []
    lines: list[Line] = []
    for i, c in enumerate(changes, 1):
        op = OPS.get(str(c.get("op", "")))
        if op is None:
            raise OpError(f"Change {i}: unknown op {c.get('op')}")
        if not ctx.can(op.action):
            raise OpError("The signed-in user's role cannot make this change; do not propose it")
        try:
            a = op.model.model_validate(c.get("args") or {})
            got = op.describe(ctx, plan, a, names)
        except OpError as e:
            raise OpError(f"Change {i} ({op.name}): {e}") from e
        ref = c.get("ref")
        if ref is not None:
            if not op.creates:
                raise OpError(f"Change {i} ({op.name}): only ops that add a record take a ref")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(ref)) or ref in names:
                raise OpError(f"Change {i}: ref must be a new short name of letters and digits")
            shown = getattr(a, op.creates, None) if not op.creates.startswith("-") else None
            names[str(ref)] = str(shown or got[0]["label"])
        lines.extend(got)
        ops.append(
            {"op": op.name, "ref": ref, "args": a.model_dump(mode="json", exclude_none=True)}
        )
    return ops, lines


def apply_ops(ctx: TenantContext, plan: Plan, ops: list[dict[str, Any]]) -> list[Any]:
    made: dict[str, str] = {}
    out = []
    for o in ops:
        op = OPS[o["op"]]
        args = resolve(dict(o["args"]), made)
        if op.name in (
            "update_ownership",
            "update_person",
            "update_entity",
            "update_outside_owner",
            "update_override",
            "update_asset",
        ):
            # Optional fields left out stay unchanged; never send them as null.
            args = {k: v for k, v in args.items() if v is not None}
        res = op.apply(ctx, plan, args)
        if o.get("ref") and isinstance(res, dict) and "id" in res:
            made[o["ref"]] = str(res["id"])
        out.append(res)
    return out
