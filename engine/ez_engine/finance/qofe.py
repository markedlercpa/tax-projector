"""Rolling quality of earnings: reported to adjusted EBITDA by month, trailing twelve months,
net working capital and peg, a valuation calculator and debt service coverage.

Planning estimates, not a valuation opinion or a lender's credit decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ez_engine.finance.statements import Period, months_back
from ez_engine.money import ZERO, cents

CATEGORIES = {
    "owner_comp": "Owner compensation to market",
    "nonrecurring": "Nonrecurring items",
    "non_operating": "Non-operating income and expense",
    "related_party": "Related-party normalization",
    "accounting": "Accounting corrections (cash to accrual, cutoff)",
    "pro_forma": "Pro forma adjustments",
    "other": "Other",
}


@dataclass(frozen=True)
class Adjustment:
    id: str
    period_end: date
    category: str
    label: str
    amount: Decimal  # positive increases EBITDA

    def as_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "period_end": self.period_end.isoformat(),
            "category": self.category,
            "label": self.label,
            "amount": str(self.amount),
        }


@dataclass
class QofeMonth:
    period_end: date
    revenue: Decimal
    reported_ebitda: Decimal
    adjustments: dict[str, Decimal]
    adjusted_ebitda: Decimal
    nwc: Decimal
    ttm_revenue: Decimal | None = None
    ttm_reported: Decimal | None = None
    ttm_adjusted: Decimal | None = None

    def as_dict(self) -> dict[str, object]:
        def s(v: Decimal | None) -> str | None:
            return None if v is None else str(v)

        return {
            "period_end": self.period_end.isoformat(),
            "revenue": str(self.revenue),
            "reported_ebitda": str(self.reported_ebitda),
            "adjustments": {k: str(v) for k, v in self.adjustments.items()},
            "total_adjustments": str(sum(self.adjustments.values(), ZERO)),
            "adjusted_ebitda": str(self.adjusted_ebitda),
            "nwc": str(self.nwc),
            "ttm_revenue": s(self.ttm_revenue),
            "ttm_reported_ebitda": s(self.ttm_reported),
            "ttm_adjusted_ebitda": s(self.ttm_adjusted),
        }


@dataclass
class QofeResult:
    months: list[QofeMonth]
    as_of: date
    ttm_revenue: Decimal | None
    ttm_reported: Decimal | None
    ttm_adjusted: Decimal | None
    ttm_by_category: dict[str, Decimal]
    nwc_peg: Decimal | None
    nwc_actual: Decimal | None
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        def s(v: Decimal | None) -> str | None:
            return None if v is None else str(v)

        return {
            "as_of": self.as_of.isoformat(),
            "months": [m.as_dict() for m in self.months],
            "ttm_revenue": s(self.ttm_revenue),
            "ttm_reported_ebitda": s(self.ttm_reported),
            "ttm_adjusted_ebitda": s(self.ttm_adjusted),
            "ttm_by_category": {k: str(v) for k, v in self.ttm_by_category.items()},
            "nwc_peg": s(self.nwc_peg),
            "nwc_actual": s(self.nwc_actual),
            "flags": self.flags,
        }


def rolling_qofe(
    periods: dict[date, Period], adjustments: list[Adjustment], as_of: date, months: int = 24
) -> QofeResult:
    ends = [d for d in months_back(as_of, months) if d in periods]
    by_month: dict[date, dict[str, Decimal]] = {}
    for a in adjustments:
        by_month.setdefault(a.period_end, {}).setdefault(a.category, ZERO)
        by_month[a.period_end][a.category] += a.amount
    rows: list[QofeMonth] = []
    for d in ends:
        p = periods[d]
        adj = by_month.get(d, {})
        rows.append(
            QofeMonth(
                d,
                p.revenue,
                cents(p.ebitda),
                dict(adj),
                cents(p.ebitda + sum(adj.values(), ZERO)),
                cents(p.nwc),
            )
        )
    idx = {r.period_end: r for r in rows}
    for r in rows:
        win = months_back(r.period_end, 12)
        if all(w in idx for w in win):
            r.ttm_revenue = cents(sum((idx[w].revenue for w in win), ZERO))
            r.ttm_reported = cents(sum((idx[w].reported_ebitda for w in win), ZERO))
            r.ttm_adjusted = cents(sum((idx[w].adjusted_ebitda for w in win), ZERO))
    flags: list[str] = []
    last = idx.get(as_of)
    win = months_back(as_of, 12)
    ttm_cat: dict[str, Decimal] = {}
    peg = None
    if all(w in idx for w in win):
        for w in win:
            for k, v in idx[w].adjustments.items():
                ttm_cat[k] = ttm_cat.get(k, ZERO) + v
        peg = cents(sum((idx[w].nwc for w in win), ZERO) / 12)
    else:
        flags.append(
            "Fewer than 12 months of statements; TTM figures and the NWC peg are not available."
        )
    orphan = [a for a in adjustments if a.period_end not in idx]
    if orphan:
        flags.append(
            f"{len(orphan)} adjustments fall in months with no statements and are left out."
        )
    flags.append(
        "Adjustments are management's and the preparer's; each needs support before it is "
        "relied on. This is not a valuation opinion."
    )
    return QofeResult(
        rows,
        as_of,
        last.ttm_revenue if last else None,
        last.ttm_reported if last else None,
        last.ttm_adjusted if last else None,
        {k: cents(v) for k, v in ttm_cat.items()},
        peg,
        last.nwc if last else None,
        flags,
    )


def _d(v: Any, default: str = "0") -> Decimal:
    if isinstance(v, float):
        raise TypeError("float is not allowed")
    return Decimal(str(v)) if v not in (None, "") else Decimal(default)


def annual_payment(principal: Decimal, rate_pct: Decimal, years: Decimal) -> Decimal:
    """Level monthly payment times 12."""
    if principal <= ZERO or years <= ZERO:
        return ZERO
    n = int((years * 12).to_integral_value(rounding=ROUND_HALF_UP))
    r = rate_pct / Decimal(100) / 12
    if r == ZERO:
        return cents(principal / n * 12)
    pmt = principal * r / (1 - (1 + r) ** -n)
    return cents(pmt * 12)


def valuation(ebitda: Decimal, inp: dict[str, Any]) -> dict[str, object]:
    """Enterprise value at low/base/high multiples, then equity value: less debt, plus cash
    (unless cash-free, debt-free), plus or minus NWC delivered vs peg, less transaction costs."""
    multiples = {k: _d(inp.get(f"multiple_{k}")) for k in ("low", "base", "high")}
    debt = _d(inp.get("debt"))
    cash = _d(inp.get("cash"))
    nwc_actual = _d(inp.get("nwc_actual"))
    peg = _d(inp.get("nwc_peg"))
    costs = _d(inp.get("transaction_costs"))
    cfdf = bool(inp.get("cash_free_debt_free", True))
    nwc_adj = nwc_actual - peg if inp.get("nwc_peg") not in (None, "") else ZERO
    cases = {}
    for k, m in multiples.items():
        ev = cents(ebitda * m)
        eq = ev + nwc_adj - costs - (debt - cash if cfdf else ZERO)
        cases[k] = {"multiple": str(m), "enterprise_value": str(ev), "equity_value": str(cents(eq))}
    return {
        "ebitda_basis": str(ebitda),
        "cases": cases,
        "debt": str(debt),
        "cash": str(cash),
        "nwc_adjustment": str(cents(nwc_adj)),
        "transaction_costs": str(costs),
        "cash_free_debt_free": cfdf,
        "notes": [
            "Enterprise value = EBITDA basis x multiple.",
            "Equity value = enterprise value - debt + cash + (NWC delivered - peg) "
            "- transaction costs.",
            "Multiples are inputs, not market evidence. This is a calculator, "
            "not a valuation opinion.",
        ],
    }


def dscr(ebitda: Decimal, inp: dict[str, Any]) -> dict[str, object]:
    """Debt service coverage: cash available for debt service / annual debt service."""
    capex = _d(inp.get("capex"))
    taxes = _d(inp.get("cash_taxes"))
    distributions = _d(inp.get("distributions"))
    owner_salary = _d(inp.get("replacement_salary"))
    existing = _d(inp.get("existing_debt_service"))
    loan = _d(inp.get("loan_amount"))
    rate = _d(inp.get("loan_rate_pct"))
    term = _d(inp.get("loan_years"), "10")
    threshold = _d(inp.get("threshold"), "1.25")
    new_ds = annual_payment(loan, rate, term)
    cads = cents(ebitda - capex - taxes - distributions - owner_salary)
    total = existing + new_ds
    ratio = (
        None if total == ZERO else (cads / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    )
    max_ds = (cads / threshold) if threshold > ZERO else ZERO
    return {
        "ebitda_basis": str(ebitda),
        "capex": str(capex),
        "cash_taxes": str(taxes),
        "distributions": str(distributions),
        "replacement_salary": str(owner_salary),
        "cash_available": str(cads),
        "existing_debt_service": str(existing),
        "new_debt_service": str(new_ds),
        "total_debt_service": str(total),
        "dscr": None if ratio is None else str(ratio),
        "threshold": str(threshold),
        "meets_threshold": None if ratio is None else ratio >= threshold,
        "max_annual_debt_service": str(cents(max_ds)),
        "headroom": str(cents(max_ds - total)),
        "notes": [
            "Cash available = EBITDA basis - capex - cash taxes - distributions "
            "- replacement salary.",
            "New debt service is a level monthly payment on the loan amount, "
            "rate and term entered.",
            "The threshold is the lender's minimum; confirm it with the lender.",
        ],
    }
