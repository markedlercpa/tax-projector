"""Remaining-months projection methods (SPEC Module 3). Slice 1: Annualize, PY seasonality,
Fixed and Hold at PY.

Amounts are in natural sign for the category: income positive for income categories, expense
positive for expense categories.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.money import ZERO, cents
from ez_engine.trace import TraceLine

METHODS = ("annualize", "py_seasonality", "fixed", "hold_at_py")
METHOD_LABELS = {
    "annualize": "Annualize",
    "py_seasonality": "PY seasonality",
    "fixed": "Fixed",
    "hold_at_py": "Hold at PY",
}
AUTH = "Firm projection method (SPEC Module 3)"


@dataclass(frozen=True)
class ProjectionInput:
    category_code: str
    py_full: Decimal
    py_ytd: Decimal
    cy_ytd: Decimal
    method: str
    months_covered: int
    fixed_monthly: Decimal | None = None
    adjustments: tuple[Decimal, ...] = ()


@dataclass(frozen=True)
class ProjectionResult:
    category_code: str
    remaining: Decimal
    adjustment_total: Decimal
    fy_projection: Decimal
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)


def compute_projection(p: ProjectionInput) -> ProjectionResult:
    if p.method not in METHODS:
        raise ValueError(f"unknown method {p.method}")
    if not 1 <= p.months_covered <= 12:
        raise ValueError("months_covered must be 1 to 12")
    remaining_months = 12 - p.months_covered
    flags: list[str] = []
    inputs = {
        "cy_ytd": str(p.cy_ytd),
        "py_ytd": str(p.py_ytd),
        "py_full": str(p.py_full),
        "months_covered": str(p.months_covered),
        "remaining_months": str(remaining_months),
    }

    if p.method == "annualize":
        remaining = cents(p.cy_ytd / Decimal(p.months_covered) * Decimal(remaining_months))
        rule = "CY YTD / months covered x remaining months"
    elif p.method == "py_seasonality":
        if p.py_ytd == 0:
            remaining = ZERO
            flags.append("PY YTD is zero; PY seasonality cannot be applied. Remaining set to 0.")
            rule = "CY YTD x (PY full year / PY YTD) - CY YTD; PY YTD is zero so remaining is 0"
        else:
            remaining = cents(p.cy_ytd * (p.py_full / p.py_ytd) - p.cy_ytd)
            rule = "CY YTD x (PY full year / PY YTD) - CY YTD"
    elif p.method == "fixed":
        if p.fixed_monthly is None:
            raise ValueError("Fixed method needs a monthly amount")
        inputs["fixed_monthly"] = str(p.fixed_monthly)
        remaining = cents(p.fixed_monthly * Decimal(remaining_months))
        rule = "Typed monthly amount x remaining months"
    else:  # hold_at_py
        remaining = cents(p.py_full - p.cy_ytd)
        rule = "FY projection held at PY full year: PY full year - CY YTD"
        flags.append("Hold at PY is an Assumption open item.")

    adjustment_total = cents(sum(p.adjustments, ZERO))
    fy = cents(p.cy_ytd + remaining + adjustment_total)
    trace = [
        TraceLine(
            key=f"{p.category_code}.remaining",
            label=f"Remaining months ({METHOD_LABELS[p.method]})",
            value=remaining,
            rule=rule,
            authority=AUTH,
            inputs=inputs,
        ),
        TraceLine(
            key=f"{p.category_code}.adjustments",
            label="Manual adjustments",
            value=adjustment_total,
            rule="Sum of manual adjustments, each with a reason",
            authority=AUTH,
            inputs={f"adjustment_{i + 1}": str(a) for i, a in enumerate(p.adjustments)},
        ),
        TraceLine(
            key=f"{p.category_code}.fy_projection",
            label="FY projection",
            value=fy,
            rule="CY YTD + remaining + manual adjustments",
            authority=AUTH,
            inputs={
                "cy_ytd": str(p.cy_ytd),
                "remaining": str(remaining),
                "adjustments": str(adjustment_total),
            },
        ),
    ]
    return ProjectionResult(
        category_code=p.category_code,
        remaining=remaining,
        adjustment_total=adjustment_total,
        fy_projection=fy,
        trace=trace,
        flags=flags,
    )
