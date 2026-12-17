"""Form 1065: ordinary business income from the FY projection plus M-1 items, guaranteed
payments (Sec. 707(c)), and partner K-1s with self-employment earnings (Sec. 1402(a))."""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.book_to_tax import OwnerShare, PLLine, book_to_tax, ownership_flag
from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine


@dataclass(frozen=True)
class Form1065Input:
    entity_id: str
    entity_name: str
    tax_year: int
    lines: tuple[PLLine, ...]
    owners: tuple[OwnerShare, ...]


@dataclass(frozen=True)
class PartnerK1:
    owner_id: str
    owner_name: str
    profit_pct: Decimal
    ordinary_income: Decimal
    guaranteed_payments: Decimal
    se_earnings: Decimal


@dataclass(frozen=True)
class Form1065Result:
    entity_id: str
    book_income: Decimal
    meals_nondeductible: Decimal
    entertainment_nondeductible: Decimal
    guaranteed_payments: Decimal
    ordinary_business_income: Decimal
    k1s: list[PartnerK1]
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)


def compute_1065(inp: Form1065Input, rates: RateTable) -> Form1065Result:
    flags: list[str] = []
    btt = book_to_tax("1065", "Form 1065", inp.lines, inp.tax_year, rates)
    trace = list(btt.trace)

    gp_total = cents(
        sum((ln.fy_projection for ln in inp.lines if ln.m1_rule == "guaranteed_payment"), ZERO)
    )
    trace.append(
        TraceLine(
            key="1065.guaranteed_payments",
            label="Guaranteed payments to partners",
            value=gp_total,
            rule="Projected guaranteed payments category (deducted in book income)",
            authority="Sec. 707(c); Form 1065 line 10",
            inputs={"guaranteed_payments_projected": str(gp_total)},
        )
    )

    obi = btt.adjusted
    trace.append(
        TraceLine(
            key="1065.obi",
            label="Ordinary business income",
            value=obi,
            rule="Book net income + M-1 nondeductible items",
            authority="Sec. 702(a)(8); Sec. 703(a); Form 1065 line 23",
            inputs={
                "book_income": str(btt.book_income),
                "meals_nondeductible": str(btt.meals_nondeductible),
                "entertainment_nondeductible": str(btt.entertainment_nondeductible),
            },
        )
    )
    flags.append(
        "Every P&L category is treated as ordinary; separately stated items "
        "(Sec. 702(a)) are not split out yet."
    )

    k1s: list[PartnerK1] = []
    blocked = ownership_flag(inp.owners)
    if blocked:
        flags.append(blocked)
    else:
        if gp_total != ZERO:
            flags.append(
                "Guaranteed payments are allocated by profit share. Actual payments by partner "
                "are not entered yet."
            )
        flags.append(
            "Every partner is treated as subject to self-employment tax on ordinary income. "
            "The limited partner exception (Sec. 1402(a)(13)) is not applied."
        )
        for o in inp.owners:
            share = o.profit_pct / Decimal("100")
            ordinary = cents(obi * share)
            gp = cents(gp_total * share)
            se = cents(ordinary + gp)
            k1s.append(PartnerK1(o.owner_id, o.owner_name, o.profit_pct, ordinary, gp, se))
            trace.append(
                TraceLine(
                    key=f"1065.k1.{o.owner_id}",
                    label=f"K-1 ordinary income: {o.owner_name}",
                    value=ordinary,
                    rule="Ordinary business income x partner profit share",
                    authority="Sec. 702(a); Sec. 704(a); Schedule K-1 (Form 1065) box 1",
                    inputs={"obi": str(obi), "profit_pct": str(o.profit_pct)},
                )
            )
            trace.append(
                TraceLine(
                    key=f"1065.k1_gp.{o.owner_id}",
                    label=f"K-1 guaranteed payments: {o.owner_name}",
                    value=gp,
                    rule="Guaranteed payments x partner profit share",
                    authority="Sec. 707(c); Schedule K-1 (Form 1065) box 4",
                    inputs={"guaranteed_payments": str(gp_total), "profit_pct": str(o.profit_pct)},
                )
            )
            trace.append(
                TraceLine(
                    key=f"1065.k1_se.{o.owner_id}",
                    label=f"K-1 self-employment earnings: {o.owner_name}",
                    value=se,
                    rule="Ordinary income share + guaranteed payments",
                    authority="Sec. 1402(a); Schedule K-1 (Form 1065) box 14 code A",
                    inputs={"ordinary_income": str(ordinary), "guaranteed_payments": str(gp)},
                )
            )
    return Form1065Result(
        entity_id=inp.entity_id,
        book_income=btt.book_income,
        meals_nondeductible=btt.meals_nondeductible,
        entertainment_nondeductible=btt.entertainment_nondeductible,
        guaranteed_payments=gp_total,
        ordinary_business_income=obi,
        k1s=k1s,
        trace=trace,
        flags=flags,
    )
