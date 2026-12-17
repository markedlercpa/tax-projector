"""Form 1120: taxable income from the FY projection plus M-1 items, and the flat corporate
income tax under Sec. 11(b). Nothing flows to the owners' 1040s."""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.book_to_tax import PLLine, book_to_tax
from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine


@dataclass(frozen=True)
class Form1120Input:
    entity_id: str
    entity_name: str
    tax_year: int
    lines: tuple[PLLine, ...]


@dataclass(frozen=True)
class Form1120Result:
    entity_id: str
    book_income: Decimal
    meals_nondeductible: Decimal
    entertainment_nondeductible: Decimal
    taxable_income: Decimal
    income_tax: Decimal
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)


def compute_1120(inp: Form1120Input, rates: RateTable) -> Form1120Result:
    flags: list[str] = []
    btt = book_to_tax("1120", "Form 1120", inp.lines, inp.tax_year, rates)
    trace = list(btt.trace)

    pre = btt.adjusted
    taxable = cents(max(pre, ZERO))
    trace.append(
        TraceLine(
            key="1120.taxable_income",
            label="Taxable income",
            value=taxable,
            rule="max(book net income + M-1 nondeductible items, 0)",
            authority="Sec. 63(a); Form 1120 line 30",
            inputs={
                "book_income": str(btt.book_income),
                "meals_nondeductible": str(btt.meals_nondeductible),
                "entertainment_nondeductible": str(btt.entertainment_nondeductible),
            },
        )
    )
    if pre < 0:
        flags.append(f"Projected loss of {-pre}: net operating loss (Sec. 172) is not carried yet.")

    corp_rate, corp_auth = rates.rate(inp.tax_year, "corp_rate")
    tax = cents(taxable * corp_rate)
    trace.append(
        TraceLine(
            key="1120.income_tax",
            label="Corporate income tax",
            value=tax,
            rule="Taxable income x corporate rate",
            authority=f"{corp_auth}; Form 1120 Schedule J line 1a",
            inputs={"taxable_income": str(taxable), "rate": str(corp_rate)},
        )
    )
    flags.append(
        "Form 1120 excludes credits, NOL carryovers (Sec. 172), the charitable limit "
        "(Sec. 170(b)(2)), dividends received deduction (Sec. 243) and the corporate "
        "AMT (Sec. 55(b)(2))."
    )
    flags.append(
        "Dividends to shareholders (Sec. 301) are not modeled. Owner pay reaches the 1040 "
        "only as W-2 wages entered on the Owner wages tab."
    )
    return Form1120Result(
        entity_id=inp.entity_id,
        book_income=btt.book_income,
        meals_nondeductible=btt.meals_nondeductible,
        entertainment_nondeductible=btt.entertainment_nondeductible,
        taxable_income=taxable,
        income_tax=tax,
        trace=trace,
        flags=flags,
    )
