"""Form 1120-S, Slice 1 scope: ordinary business income from the FY projection plus M-1 items
(meals per Sec. 274(n), entertainment per Sec. 274(a)), and K-1 ordinary income by owner share.
"""

from dataclasses import dataclass, field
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
    m1_rule: str  # none, meals, entertainment
    fy_projection: Decimal


@dataclass(frozen=True)
class OwnerShare:
    owner_id: str
    owner_name: str
    profit_pct: Decimal  # 100 = 100%


@dataclass(frozen=True)
class Form1120SInput:
    entity_id: str
    entity_name: str
    tax_year: int
    lines: tuple[PLLine, ...]
    owners: tuple[OwnerShare, ...]


@dataclass(frozen=True)
class K1:
    owner_id: str
    owner_name: str
    profit_pct: Decimal
    ordinary_income: Decimal


@dataclass(frozen=True)
class Form1120SResult:
    entity_id: str
    book_income: Decimal
    meals_nondeductible: Decimal
    entertainment_nondeductible: Decimal
    ordinary_business_income: Decimal
    k1s: list[K1]
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)


def compute_1120s(inp: Form1120SInput, rates: RateTable) -> Form1120SResult:
    flags: list[str] = []
    income = sum((ln.fy_projection for ln in inp.lines if ln.pl_section in INCOME_SECTIONS), ZERO)
    deductions = sum(
        (ln.fy_projection for ln in inp.lines if ln.pl_section in DEDUCTION_SECTIONS), ZERO
    )
    book_income = cents(income - deductions)
    trace = [
        TraceLine(
            key="1120s.book_income",
            label="Book net income (projected)",
            value=book_income,
            rule="Sum of projected income categories - sum of projected COGS and expense",
            authority="Form 1120-S Schedule M-1 line 1",
            inputs={"income": str(income), "cogs_and_expense": str(deductions)},
        )
    ]

    meals_total = sum((ln.fy_projection for ln in inp.lines if ln.m1_rule == "meals"), ZERO)
    meals_pct, meals_auth = rates.rate(inp.tax_year, "meals_disallowed_pct")
    meals_nd = cents(max(meals_total, ZERO) * meals_pct)
    trace.append(
        TraceLine(
            key="1120s.m1_meals",
            label="M-1: meals not deductible",
            value=meals_nd,
            rule="Projected meals x disallowed percentage",
            authority=meals_auth,
            inputs={"meals_projected": str(meals_total), "disallowed_pct": str(meals_pct)},
        )
    )

    ent_total = sum((ln.fy_projection for ln in inp.lines if ln.m1_rule == "entertainment"), ZERO)
    ent_pct, ent_auth = rates.rate(inp.tax_year, "entertainment_disallowed_pct")
    ent_nd = cents(max(ent_total, ZERO) * ent_pct)
    trace.append(
        TraceLine(
            key="1120s.m1_entertainment",
            label="M-1: entertainment not deductible",
            value=ent_nd,
            rule="Projected entertainment x disallowed percentage",
            authority=ent_auth,
            inputs={"entertainment_projected": str(ent_total), "disallowed_pct": str(ent_pct)},
        )
    )

    obi = cents(book_income + meals_nd + ent_nd)
    trace.append(
        TraceLine(
            key="1120s.obi",
            label="Ordinary business income",
            value=obi,
            rule="Book net income + M-1 nondeductible items",
            authority="Sec. 1363(b); Form 1120-S line 21",
            inputs={
                "book_income": str(book_income),
                "meals_nondeductible": str(meals_nd),
                "entertainment_nondeductible": str(ent_nd),
            },
        )
    )
    flags.append(
        "Slice 1: every P&L category is treated as ordinary; separately stated items "
        "(Sec. 1366(a)(1)(A)) are not split out yet."
    )

    total_pct = sum((o.profit_pct for o in inp.owners), ZERO)
    k1s: list[K1] = []
    if not inp.owners:
        flags.append("No owner on file: K-1 not issued.")
    elif total_pct != Decimal("100"):
        flags.append(f"Ownership totals {total_pct}%, not 100%. K-1 not issued.")
    else:
        for o in inp.owners:
            amt = cents(obi * o.profit_pct / Decimal("100"))
            k1s.append(K1(o.owner_id, o.owner_name, o.profit_pct, amt))
            trace.append(
                TraceLine(
                    key=f"1120s.k1.{o.owner_id}",
                    label=f"K-1 ordinary income: {o.owner_name}",
                    value=amt,
                    rule="Ordinary business income x owner share",
                    authority="Sec. 1366(a); Sec. 1377(a); Schedule K-1 line 1",
                    inputs={"obi": str(obi), "profit_pct": str(o.profit_pct)},
                )
            )
    return Form1120SResult(
        entity_id=inp.entity_id,
        book_income=book_income,
        meals_nondeductible=meals_nd,
        entertainment_nondeductible=ent_nd,
        ordinary_business_income=obi,
        k1s=k1s,
        trace=trace,
        flags=flags,
    )
