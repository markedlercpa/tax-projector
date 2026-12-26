"""Request bodies. Money arrives as strings and is parsed to Decimal; floats are refused."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MoneyStr = str


def _money(v: object) -> Decimal:
    if isinstance(v, float):
        raise ValueError("send money as a string, not a float")
    try:
        d = Decimal(str(v))
    except Exception as e:
        raise ValueError("not a valid amount") from e
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("amounts have at most 2 decimals")
    return d


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TenantCreate(Strict):
    name: str = Field(min_length=1, max_length=200)
    ignition_link: str = Field(default="", max_length=500)


class TenantUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    ignition_link: str | None = Field(default=None, max_length=500)
    sharepoint_folder: str | None = Field(default=None, max_length=400)
    status: Literal["active", "archived"] | None = None


class MemberCreate(Strict):
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(default="", max_length=200)
    plan_role: Literal["partner", "manager", "preparer", "viewer", "client"]

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v:
            raise ValueError("enter an email address")
        return v


ReturnForm = Literal["1120-S", "1065", "1120", "Schedule C", "Disregarded"]
State = Literal["", "MD", "VA", "DC", "other"]
FilingStatus = Literal["mfj", "single", "mfs", "hoh"]


BooksSource = Literal["qbo", "import", "manual"]
OutsideType = Literal[
    "corporation", "individual", "partnership", "trust", "tax_exempt", "foreign", "other"
]


class EntityUpdate(Strict):
    legal_name: str | None = Field(default=None, min_length=1, max_length=200)
    return_form: ReturnForm | None = None
    fye_month: int | None = Field(default=None, ge=1, le=12)
    books_source: BooksSource | None = None
    # "" clears the EIN on file; omit to leave it unchanged.
    ein: str | None = Field(default=None, pattern=r"^(\d{2}-?\d{7})?$")
    state: State | None = None
    sstb: bool | None = None
    ptet_elected: bool | None = None


class MemberUpdate(Strict):
    display_name: str | None = Field(default=None, max_length=200)
    plan_role: Literal["partner", "manager", "preparer", "viewer", "client"] | None = None


class TaxpayerUpdate(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    type: Literal["individual", "couple"] | None = None
    filing_status: FilingStatus | None = None
    state: State | None = None


class OwnershipUpdate(Strict):
    profit_pct: str | None = None
    material_participation: bool | None = None
    limited_partner: bool | None = None

    @field_validator("profit_pct")
    @classmethod
    def _pct(cls, v: str | None) -> str | None:
        if v is None:
            return v
        d = Decimal(v)
        if not Decimal("0") < d <= Decimal("100"):
            raise ValueError("percent must be over 0 and at most 100")
        return v


class PlanUpdate(Strict):
    ytd_period_end: date | None = None
    basis: Literal["Accrual", "Cash"] | None = None


class EntityCreate(Strict):
    legal_name: str = Field(min_length=1, max_length=200)
    return_form: ReturnForm = "1120-S"
    fye_month: int = Field(ge=1, le=12)
    books_source: BooksSource = "qbo"
    ein: str | None = Field(default=None, pattern=r"^\d{2}-?\d{7}$")
    state: State = ""
    sstb: bool = False
    ptet_elected: bool = False
    diagram_x: float | None = None
    diagram_y: float | None = None


class TaxpayerCreate(Strict):
    display_name: str = Field(min_length=1, max_length=200)
    type: Literal["individual", "couple"] = "couple"
    filing_status: FilingStatus = "mfj"
    state: State = ""
    diagram_x: float | None = None
    diagram_y: float | None = None


class OutsideOwnerCreate(Strict):
    name: str = Field(min_length=1, max_length=200)
    owner_type: OutsideType = "other"
    note: str = Field(default="", max_length=500)
    diagram_x: float | None = None
    diagram_y: float | None = None


class OutsideOwnerUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    owner_type: OutsideType | None = None
    note: str | None = Field(default=None, max_length=500)


class OwnershipCreate(Strict):
    owner_taxpayer_id: str | None = None
    owner_entity_id: str | None = None
    owner_outside_id: str | None = None
    owned_entity_id: str
    profit_pct: str
    material_participation: bool = True
    limited_partner: bool = False

    @field_validator("profit_pct")
    @classmethod
    def _pct(cls, v: str) -> str:
        d = Decimal(v)
        if not Decimal("0") < d <= Decimal("100"):
            raise ValueError("percent must be over 0 and at most 100")
        return v


class PlanCreate(Strict):
    tax_year: int = Field(ge=2020, le=2100)
    ytd_period_end: date
    basis: Literal["Accrual", "Cash"] = "Accrual"


class MappingUpdate(Strict):
    tax_category_code: str | None


class BulkMapping(Strict):
    accept_suggestions: bool = True


class ProjectionUpdate(Strict):
    method: Literal["annualize", "py_seasonality", "fixed", "hold_at_py"]
    fixed_monthly: str | None = None

    @field_validator("fixed_monthly")
    @classmethod
    def _fixed(cls, v: str | None) -> str | None:
        if v is not None:
            _money(v)
        return v


class AdjustmentUpdate(Strict):
    amount: str | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=1000)
    category: Literal["Assumption", "Estimate", "Known event"] | None = None
    source_note: str | None = Field(default=None, max_length=500)

    @field_validator("amount")
    @classmethod
    def _amount(cls, v: str | None) -> str | None:
        if v is not None:
            _money(v)
        return v

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("a reason is required")
        return v.strip() if v is not None else v


class AdjustmentCreate(Strict):
    target_kind: Literal["projection", "w2_wages"]
    entity_id: str | None = None
    tax_category_code: str | None = None
    taxpayer_id: str | None = None
    amount: str
    reason: str = Field(min_length=1, max_length=1000)
    category: Literal["Assumption", "Estimate", "Known event"] = "Assumption"
    source_note: str = Field(default="", max_length=500)

    @field_validator("amount")
    @classmethod
    def _amount(cls, v: str) -> str:
        _money(v)
        return v

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("a reason is required")
        return v.strip()


class TbAmount(Strict):
    debit: MoneyStr = "0"
    credit: MoneyStr = "0"

    @field_validator("debit", "credit", mode="before")
    @classmethod
    def _amount(cls, v: object) -> str:
        if v is None or (isinstance(v, str) and not v.strip()):
            return "0"
        d = _money(str(v).replace(",", "").replace("$", "").strip() if isinstance(v, str) else v)
        if d < 0:
            raise ValueError("enter debits and credits as positive amounts")
        return str(d)


class TbEntryRow(Strict):
    account: str = Field(min_length=1, max_length=200)
    acct_type: str = Field(default="", max_length=60)
    py_fye: TbAmount = Field(default_factory=TbAmount)
    py_ytd: TbAmount = Field(default_factory=TbAmount)
    cy_ytd: TbAmount = Field(default_factory=TbAmount)


class TbEntry(Strict):
    source: Literal["import", "manual"]
    file_name: str = Field(default="", max_length=200)
    rows: list[TbEntryRow] = Field(min_length=1, max_length=2000)


class NodePosition(Strict):
    kind: Literal["entity", "taxpayer", "outside"]
    id: str
    x: float
    y: float


class PositionsUpdate(Strict):
    nodes: list[NodePosition] = Field(max_length=500)


class PlanInputValue(Strict):
    scope: Literal["taxpayer", "entity", "owner"]
    taxpayer_id: str | None = None
    entity_id: str | None = None
    key: str = Field(min_length=1, max_length=60)
    # null removes the value
    amount: str | None = None
    note: str = Field(default="", max_length=500)

    @field_validator("amount")
    @classmethod
    def _amount(cls, v: str | None) -> str | None:
        if v is not None:
            _money(v)
        return v


class PlanInputsUpdate(Strict):
    values: list[PlanInputValue] = Field(min_length=1, max_length=500)


class CompScenario(Strict):
    entity_id: str
    amounts: list[str] = Field(min_length=1, max_length=8)

    @field_validator("amounts")
    @classmethod
    def _amounts(cls, v: list[str]) -> list[str]:
        for a in v:
            if _money(a) < 0:
                raise ValueError("amounts cannot be negative")
        return v


class EntityScenario(Strict):
    entity_id: str
    officer_comp: str | None = None
    dividends: str | None = None

    @field_validator("officer_comp", "dividends")
    @classmethod
    def _amt(cls, v: str | None) -> str | None:
        if v is not None and _money(v) < 0:
            raise ValueError("amounts cannot be negative")
        return v


# Fixed assets ----------------------------------------------------------------------------


def _nonneg_money(v: str | None) -> str | None:
    if v is None:
        return v
    d = _money(v)
    if d < 0:
        raise ValueError("amount cannot be negative")
    return str(d)


def _pct_0_100(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    try:
        d = Decimal(v)
    except Exception as e:
        raise ValueError("not a valid percent") from e
    if not Decimal(0) <= d <= Decimal(100):
        raise ValueError("percent must be 0 to 100")
    return str(d)


class AssetCreate(Strict):
    description: str = Field(min_length=1, max_length=200)
    class_key: str = Field(min_length=1, max_length=40)
    cost: MoneyStr
    placed_in_service: date
    sec179: MoneyStr = "0"
    bonus_pct: str | None = None  # 0-100; blank uses the rate table for the year
    bonus_elect_out: bool = False
    disposed_on: date | None = None
    sale_price: MoneyStr = "0"
    note: str = Field(default="", max_length=500)
    book_method: Literal["tax", "sl", "none"] = "tax"
    book_life_months: int | None = Field(default=None, ge=1, le=1200)

    _m = field_validator("cost", "sec179", "sale_price")(_nonneg_money)
    _b = field_validator("bonus_pct")(_pct_0_100)


class AssetUpdate(Strict):
    description: str | None = Field(default=None, min_length=1, max_length=200)
    class_key: str | None = Field(default=None, min_length=1, max_length=40)
    cost: MoneyStr | None = None
    placed_in_service: date | None = None
    sec179: MoneyStr | None = None
    bonus_pct: str | None = None
    clear_bonus_pct: bool = False
    bonus_elect_out: bool | None = None
    disposed_on: date | None = None
    clear_disposal: bool = False
    sale_price: MoneyStr | None = None
    note: str | None = Field(default=None, max_length=500)
    book_method: Literal["tax", "sl", "none"] | None = None
    book_life_months: int | None = Field(default=None, ge=1, le=1200)

    _m = field_validator("cost", "sec179", "sale_price")(_nonneg_money)
    _b = field_validator("bonus_pct")(_pct_0_100)


class AssetImport(Strict):
    csv: str = Field(min_length=1, max_length=2_000_000)


# Multi-year projector --------------------------------------------------------------------


def _growth_pct(v: str) -> str:
    try:
        d = Decimal(v or "0")
    except Exception as e:
        raise ValueError("not a valid percent") from e
    if not Decimal(-100) < d <= Decimal(1000):
        raise ValueError("growth must be over -100% and at most 1000%")
    return str(d)


class GrowthIn(Strict):
    revenue_pct: str = "0"
    expense_pct: str = "0"
    wage_pct: str = "0"

    _g = field_validator("revenue_pct", "expense_pct", "wage_pct")(_growth_pct)


class EntityGrowthIn(Strict):
    entity_id: str
    years: list[GrowthIn] = Field(max_length=9)


class ExitIn(Strict):
    enabled: bool = False
    year: int
    entity_id: str
    kind: Literal["asset", "stock"] = "stock"
    price: MoneyStr = "0"
    selling_costs: MoneyStr = "0"
    equipment_value: MoneyStr | None = None
    real_property_value: MoneyStr | None = None
    other_asset_basis: MoneyStr = "0"
    apply_qsbs: bool = False

    _m = field_validator(
        "price", "selling_costs", "equipment_value", "real_property_value", "other_asset_basis"
    )(_nonneg_money)


class MultiYearSettings(Strict):
    years: int = Field(default=5, ge=2, le=10)
    growth: list[GrowthIn] = Field(default_factory=list, max_length=9)
    entity_growth: list[EntityGrowthIn] = Field(default_factory=list, max_length=100)
    rate_index_pct: str = "0"
    exit: ExitIn | None = None

    @field_validator("rate_index_pct")
    @classmethod
    def _idx(cls, v: str) -> str:
        d = Decimal(v or "0")
        if not Decimal(-10) <= d <= Decimal(20):
            raise ValueError("rate index must be -10% to 20%")
        return str(d)
