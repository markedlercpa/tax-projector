"""Shared book-to-tax step for every entity return: projected book income plus the Schedule
M-1 nondeductible items (meals per Sec. 274(n), entertainment per Sec. 274(a))."""

from dataclasses import dataclass
from decimal import Decimal

from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine

INCOME_SECTIONS = ("income", "other_income")
DEDUCTION_SECTIONS = ("cogs", "expense", "other_expense")


@dataclass(frozen=True)
class PLLine:
    category_code: str
    category_name: str
    pl_section: str  # income, cogs, expense, other_income, other_expense
    m1_rule: str  # none, meals, entertainment, guaranteed_payment
    fy_projection: Decimal


@dataclass(frozen=True)
class OwnerShare:
    owner_id: str
    owner_name: str
    profit_pct: Decimal  # 100 = 100%


@dataclass(frozen=True)
class BookToTax:
    book_income: Decimal
    meals_nondeductible: Decimal
    entertainment_nondeductible: Decimal
    trace: list[TraceLine]

    @property
    def adjusted(self) -> Decimal:
        return cents(self.book_income + self.meals_nondeductible + self.entertainment_nondeductible)


def book_to_tax(
    prefix: str, form_label: str, lines: tuple[PLLine, ...], tax_year: int, rates: RateTable
) -> BookToTax:
    income = sum((ln.fy_projection for ln in lines if ln.pl_section in INCOME_SECTIONS), ZERO)
    deductions = sum(
        (ln.fy_projection for ln in lines if ln.pl_section in DEDUCTION_SECTIONS), ZERO
    )
    book_income = cents(income - deductions)
    trace = [
        TraceLine(
            key=f"{prefix}.book_income",
            label="Book net income (projected)",
            value=book_income,
            rule="Sum of projected income categories - sum of projected COGS and expense",
            authority=f"{form_label} Schedule M-1 line 1",
            inputs={"income": str(income), "cogs_and_expense": str(deductions)},
        )
    ]

    meals_total = sum((ln.fy_projection for ln in lines if ln.m1_rule == "meals"), ZERO)
    meals_pct, meals_auth = rates.rate(tax_year, "meals_disallowed_pct")
    meals_nd = cents(max(meals_total, ZERO) * meals_pct)
    trace.append(
        TraceLine(
            key=f"{prefix}.m1_meals",
            label="M-1: meals not deductible",
            value=meals_nd,
            rule="Projected meals x disallowed percentage",
            authority=meals_auth,
            inputs={"meals_projected": str(meals_total), "disallowed_pct": str(meals_pct)},
        )
    )

    ent_total = sum((ln.fy_projection for ln in lines if ln.m1_rule == "entertainment"), ZERO)
    ent_pct, ent_auth = rates.rate(tax_year, "entertainment_disallowed_pct")
    ent_nd = cents(max(ent_total, ZERO) * ent_pct)
    trace.append(
        TraceLine(
            key=f"{prefix}.m1_entertainment",
            label="M-1: entertainment not deductible",
            value=ent_nd,
            rule="Projected entertainment x disallowed percentage",
            authority=ent_auth,
            inputs={"entertainment_projected": str(ent_total), "disallowed_pct": str(ent_pct)},
        )
    )
    return BookToTax(book_income, meals_nd, ent_nd, trace)


def ownership_flag(owners: tuple[OwnerShare, ...]) -> str | None:
    """None when owners exist and total exactly 100%; otherwise the reason K-1s are withheld."""
    if not owners:
        return "No owner on file: K-1 not issued."
    total = sum((o.profit_pct for o in owners), ZERO)
    if total != Decimal("100"):
        return f"Ownership totals {total}%, not 100%. K-1 not issued."
    return None
