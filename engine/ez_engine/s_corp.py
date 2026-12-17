"""Form 1120-S, Slice 1 scope: ordinary business income from the FY projection plus M-1 items
(meals per Sec. 274(n), entertainment per Sec. 274(a)), and K-1 ordinary income by owner share.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.book_to_tax import OwnerShare, PLLine, book_to_tax, ownership_flag
from ez_engine.money import cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine

__all__ = ["K1", "Form1120SInput", "Form1120SResult", "OwnerShare", "PLLine", "compute_1120s"]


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
    btt = book_to_tax("1120s", "Form 1120-S", inp.lines, inp.tax_year, rates)
    trace = list(btt.trace)
    book_income, meals_nd, ent_nd = (
        btt.book_income,
        btt.meals_nondeductible,
        btt.entertainment_nondeductible,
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

    k1s: list[K1] = []
    blocked = ownership_flag(inp.owners)
    if blocked:
        flags.append(blocked)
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
