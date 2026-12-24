"""Compliance workpaper arithmetic: state apportionment factors, straight-line book
depreciation for the fixed asset ledger, and the Schedule M-1 roll from book income to
income per return.

Weights for the apportionment formula come from the rate table (seed rows per state), never
from code. A factor whose everywhere amount is zero is left out and the remaining weights are
used, which is the missing-factor rule of Va. Code § 58.1-408(A).
"""

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ez_engine.money import ZERO, cents

FACTOR_PLACES = Decimal("0.000001")


def _ratio(num: Decimal, den: Decimal) -> Decimal | None:
    if den == 0:
        return None
    return (num / den).quantize(FACTOR_PLACES)


@dataclass(frozen=True)
class FactorInput:
    sales: Decimal = ZERO
    payroll: Decimal = ZERO
    property_begin: Decimal = ZERO
    property_end: Decimal = ZERO

    @property
    def property_avg(self) -> Decimal:
        """Average of beginning and ending property values."""
        return cents((self.property_begin + self.property_end) / 2)


@dataclass(frozen=True)
class Apportionment:
    state: str
    sales_factor: Decimal | None
    payroll_factor: Decimal | None
    property_factor: Decimal | None
    weights: dict[str, Decimal]
    pct: Decimal | None
    authority: str
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        def s(v: Decimal | None) -> str | None:
            return None if v is None else str(v)

        return {
            "state": self.state,
            "sales_factor": s(self.sales_factor),
            "payroll_factor": s(self.payroll_factor),
            "property_factor": s(self.property_factor),
            "weights": {k: str(v) for k, v in self.weights.items()},
            "pct": s(self.pct),
            "authority": self.authority,
            "flags": list(self.flags),
        }


def apportion(
    state: str,
    inside: FactorInput,
    everywhere: FactorInput,
    weights: dict[str, Decimal],
    authority: str,
) -> Apportionment:
    """Weighted apportionment fraction for one state."""
    flags: list[str] = []
    factors = {
        "sales": _ratio(inside.sales, everywhere.sales),
        "payroll": _ratio(inside.payroll, everywhere.payroll),
        "property": _ratio(inside.property_avg, everywhere.property_avg),
    }
    for k, v in factors.items():
        if v is not None and v > 1:
            flags.append(f"{state} {k} factor is over 100%: the state amount exceeds everywhere.")
    used = {k: w for k, w in weights.items() if w and factors.get(k) is not None}
    dropped = [k for k, w in weights.items() if w and factors.get(k) is None]
    if dropped:
        flags.append(
            f"{state}: no everywhere amount for {', '.join(dropped)}; that factor is left out "
            "and the remaining weights are used."
        )
    total_w = sum(used.values(), ZERO)
    pct: Decimal | None = None
    if total_w:
        num = sum(((factors[k] or ZERO) * w for k, w in used.items()), ZERO)
        pct = (num / total_w).quantize(FACTOR_PLACES)
    else:
        flags.append(f"{state}: no factor with an everywhere amount; apportionment not computed.")
    return Apportionment(
        state,
        factors["sales"],
        factors["payroll"],
        factors["property"],
        weights,
        pct,
        authority,
        flags,
    )


def _months_between(start: date, end: date) -> int:
    """Whole months from the start month through the end month, both included."""
    return (end.year - start.year) * 12 + end.month - start.month + 1


@dataclass(frozen=True)
class BookDepreciation:
    beginning_accumulated: Decimal
    current: Decimal
    ending_accumulated: Decimal


def book_straight_line(
    cost: Decimal,
    placed_in_service: date,
    life_months: int,
    period_end: date,
    disposed_on: date | None = None,
) -> BookDepreciation:
    """Straight-line book depreciation for the 12 months ending ``period_end``: a full month
    in the month placed in service and none in the month of disposal (a firm book convention,
    not a tax rule)."""
    if life_months <= 0:
        return BookDepreciation(ZERO, ZERO, ZERO)
    monthly = cost / life_months

    def through(d: date) -> Decimal:
        if d < placed_in_service:
            return ZERO
        months = _months_between(placed_in_service, d)
        if disposed_on is not None and disposed_on <= d:
            months = min(months, max(_months_between(placed_in_service, disposed_on) - 1, 0))
        return cents(min(monthly * min(months, life_months), cost))

    py = period_end.year - 1
    prior = date(py, period_end.month, calendar.monthrange(py, period_end.month)[1])
    begin = through(prior)
    end = through(period_end)
    return BookDepreciation(begin, cents(end - begin), end)


@dataclass(frozen=True)
class M1Item:
    key: str
    label: str
    line: str
    side: str  # add or subtract
    amount: Decimal  # effect on income per return: positive increases it
    kind: str  # temporary or permanent
    source: str  # computed or manual


@dataclass(frozen=True)
class M1Result:
    book_income: Decimal
    additions: Decimal
    subtractions: Decimal
    income_per_return: Decimal
    lines: list[dict[str, object]]
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "book_income": str(self.book_income),
            "additions": str(self.additions),
            "subtractions": str(self.subtractions),
            "income_per_return": str(self.income_per_return),
            "lines": self.lines,
            "flags": list(self.flags),
        }


def m1_schedule(book_income: Decimal, items: list[M1Item]) -> M1Result:
    """Schedule M-1: book income plus the add lines less the subtract lines. Each item is
    shown on its line as a positive amount; an item whose sign does not fit its line side is
    flagged for the preparer to move."""
    flags: list[str] = []
    by_line: dict[tuple[str, str], dict[str, object]] = {}
    add = sub = ZERO
    for it in items:
        if it.amount == 0:
            continue
        if it.side == "add":
            add += it.amount
            if it.amount < 0:
                flags.append(f"{it.label}: decreases income but sits on add line {it.line}.")
        else:
            sub += -it.amount
            if it.amount > 0:
                flags.append(f"{it.label}: increases income but sits on subtract line {it.line}.")
        row = by_line.setdefault(
            (it.side, it.line),
            {"line": it.line, "side": it.side, "amount": ZERO, "items": []},
        )
        shown = it.amount if it.side == "add" else -it.amount
        row["amount"] = row["amount"] + shown  # type: ignore[operator]
        row["items"].append(  # type: ignore[attr-defined]
            {
                "key": it.key,
                "label": it.label,
                "amount": str(cents(shown)),
                "kind": it.kind,
                "source": it.source,
            }
        )
    lines = [
        {**v, "amount": str(cents(v["amount"]))}  # type: ignore[arg-type]
        for _, v in sorted(by_line.items(), key=lambda kv: (kv[0][0] != "add", kv[0][1]))
    ]
    add, sub = cents(add), cents(sub)
    return M1Result(book_income, add, sub, cents(book_income + add - sub), lines, flags)
