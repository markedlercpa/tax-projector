"""Request bodies for the accounting and finance section."""

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas import Strict

FinGroup = Literal[
    "revenue",
    "cogs",
    "opex",
    "depreciation",
    "other_income",
    "other_expense",
    "interest",
    "income_tax",
    "cash",
    "ar",
    "inventory",
    "other_current_assets",
    "fixed_assets",
    "other_assets",
    "ap",
    "credit_cards",
    "accrued_liabilities",
    "deferred_revenue",
    "current_debt",
    "long_term_debt",
    "equity",
]
QofeCategory = Literal[
    "owner_comp", "nonrecurring", "non_operating", "related_party", "accounting", "pro_forma",
    "other",
]  # fmt: skip


def _dec(v: object) -> Decimal:
    if isinstance(v, float):
        raise ValueError("send numbers as strings, not floats")
    try:
        return Decimal(str(v).replace(",", "").strip())
    except Exception as e:
        raise ValueError("not a valid number") from e


def _month_end(d: date) -> date:
    import calendar

    if d.day != calendar.monthrange(d.year, d.month)[1]:
        raise ValueError("use a month-end date")
    return d


class FinPull(Strict):
    through: date
    months: int = Field(default=24, ge=1, le=36)
    basis: Literal["Accrual", "Cash"] = "Accrual"

    @field_validator("through")
    @classmethod
    def _me(cls, v: date) -> date:
        return _month_end(v)


class FinTbRow(Strict):
    account: str = Field(min_length=1, max_length=200)
    acct_type: str = Field(default="", max_length=60)
    debit: str = Field(default="", max_length=30)
    credit: str = Field(default="", max_length=30)


class FinImport(Strict):
    period_end: date
    source: Literal["import", "manual"] = "import"
    rows: list[FinTbRow] = Field(default_factory=list, max_length=3000)
    csv: str = Field(default="", max_length=500_000)

    @field_validator("period_end")
    @classmethod
    def _me(cls, v: date) -> date:
        return _month_end(v)


class AccountGroup(Strict):
    fin_group: FinGroup | None = None


class CloseCreate(Strict):
    period_end: date

    @field_validator("period_end")
    @classmethod
    def _me(cls, v: date) -> date:
        return _month_end(v)


class CloseTaskIn(Strict):
    section: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    due_day: int = Field(default=5, ge=0, le=60)
    assignee: str = Field(default="", max_length=200)
    reviewer: str = Field(default="", max_length=200)


class CloseTaskPatch(Strict):
    section: str | None = Field(default=None, min_length=1, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_day: int | None = Field(default=None, ge=0, le=60)
    assignee: str | None = Field(default=None, max_length=200)
    reviewer: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)
    position: int | None = Field(default=None, ge=0, le=10_000)


class CloseTaskAction(Strict):
    action: Literal["start", "prepare", "review", "na", "reopen"]


class MeasurableIn(Strict):
    title: str = Field(min_length=1, max_length=120)
    owner: str = Field(default="", max_length=200)
    entity_id: str | None = None
    source: Literal["auto", "manual"]
    metric_key: str = Field(default="", max_length=60)
    unit: Literal["usd", "pct", "ratio", "days", "months", "number"] = "number"
    goal: str | None = Field(default=None, max_length=30)
    op: Literal[">=", "<=", "="] = ">="
    grain: Literal["weekly", "monthly"] = "weekly"
    position: int = Field(default=0, ge=0, le=10_000)

    @field_validator("goal")
    @classmethod
    def _goal(cls, v: str | None) -> str | None:
        if v is None or v.strip() == "":
            return None
        _dec(v)
        return v.strip()


class MeasurablePatch(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    owner: str | None = Field(default=None, max_length=200)
    unit: Literal["usd", "pct", "ratio", "days", "months", "number"] | None = None
    goal: str | None = Field(default=None, max_length=30)
    clear_goal: bool = False
    op: Literal[">=", "<=", "="] | None = None
    position: int | None = Field(default=None, ge=0, le=10_000)
    active: bool | None = None

    @field_validator("goal")
    @classmethod
    def _goal(cls, v: str | None) -> str | None:
        if v is None or v.strip() == "":
            return None
        _dec(v)
        return v.strip()


class MeasurableValueIn(Strict):
    value: str = Field(min_length=1, max_length=30)
    note: str = Field(default="", max_length=500)

    @field_validator("value")
    @classmethod
    def _v(cls, v: str) -> str:
        _dec(v)
        return v.strip()


class CashModel(Strict):
    model: dict[str, Any]


class CashSources(Strict):
    as_of: date | None = None
    ar: list[dict[str, Any]] | None = Field(default=None, max_length=5000)
    ap: list[dict[str, Any]] | None = Field(default=None, max_length=5000)
    billings: list[dict[str, Any]] | None = Field(default=None, max_length=5000)


class AdjustmentIn(Strict):
    period_end: date
    category: QofeCategory
    label: str = Field(min_length=1, max_length=200)
    amount: str = Field(min_length=1, max_length=30)
    support: str = Field(default="", max_length=2000)

    @field_validator("period_end")
    @classmethod
    def _me(cls, v: date) -> date:
        return _month_end(v)

    @field_validator("amount")
    @classmethod
    def _amt(cls, v: str) -> str:
        d = _dec(v)
        if d != d.quantize(Decimal("0.01")):
            raise ValueError("amounts have at most 2 decimals")
        return str(d)


class AdjustmentPatch(Strict):
    period_end: date | None = None
    category: QofeCategory | None = None
    label: str | None = Field(default=None, min_length=1, max_length=200)
    amount: str | None = Field(default=None, max_length=30)
    support: str | None = Field(default=None, max_length=2000)

    @field_validator("period_end")
    @classmethod
    def _pe(cls, v: date | None) -> date | None:
        return None if v is None else _month_end(v)

    @field_validator("amount")
    @classmethod
    def _amt(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return str(_dec(v))


NumStr = str


class ValuationIn(Strict):
    ebitda_basis: Literal["ttm_adjusted", "ttm_reported"] = "ttm_adjusted"
    multiple_low: NumStr = "3"
    multiple_base: NumStr = "4"
    multiple_high: NumStr = "5"
    debt: NumStr | None = None
    cash: NumStr | None = None
    nwc_peg: NumStr | None = None
    transaction_costs: NumStr = "0"
    cash_free_debt_free: bool = True

    @field_validator(
        "multiple_low", "multiple_base", "multiple_high", "debt", "cash", "nwc_peg",
        "transaction_costs",
    )  # fmt: skip
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        if v is None or str(v).strip() == "":
            return None
        return str(_dec(v))


class DscrIn(Strict):
    capex: NumStr = "0"
    cash_taxes: NumStr = "0"
    distributions: NumStr = "0"
    replacement_salary: NumStr = "0"
    existing_debt_service: NumStr | None = None
    loan_amount: NumStr = "0"
    loan_rate_pct: NumStr = "0"
    loan_years: NumStr = "10"
    threshold: NumStr = "1.25"

    @field_validator(
        "capex", "cash_taxes", "distributions", "replacement_salary", "existing_debt_service",
        "loan_amount", "loan_rate_pct", "loan_years", "threshold",
    )  # fmt: skip
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        if v is None or str(v).strip() == "":
            return None
        return str(_dec(v))


class QofeSettings(Strict):
    valuation: ValuationIn | None = None
    dscr: DscrIn | None = None


class Commentary(Strict):
    period_end: date
    text: str = Field(default="", max_length=10_000)
