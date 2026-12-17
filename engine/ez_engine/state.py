"""Resident state income tax for Maryland, Virginia and the District of Columbia.

The state return starts from federal AGI with no state modifications. Itemized deductions are
federal itemized deductions without state and local income taxes. Credits for pass-through
entity tax paid by MD and VA entities on the resident's share are applied. Credits for taxes
paid to other states and nonresident returns are not modeled.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.money import ZERO, cents
from ez_engine.rates import Bracket, RateTable
from ez_engine.trace import TraceLine, Tracer

STATES = ("MD", "VA", "DC")


def bracket_tax(taxable: Decimal, brackets: list[Bracket]) -> Decimal:
    """Tax by rate schedule, bottom up."""
    tax = ZERO
    for i, b in enumerate(brackets):
        top = brackets[i + 1].floor if i + 1 < len(brackets) else None
        if taxable <= b.floor:
            break
        span_top = taxable if top is None else min(taxable, top)
        tax += (span_top - b.floor) * b.rate
    return cents(tax)


@dataclass(frozen=True)
class StateInput:
    state: str
    tax_year: int
    filing_status: str
    federal_agi: Decimal
    itemized_excluding_income_taxes: Decimal
    net_capital_gain: Decimal
    dependents: int
    local_rate_pct: Decimal | None
    ptet_credits: dict[str, Decimal]
    withholding: Decimal = ZERO
    estimates_paid: Decimal = ZERO


@dataclass(frozen=True)
class StateResult:
    state: str
    taxable_income: Decimal
    state_tax: Decimal
    local_tax: Decimal
    ptet_credit: Decimal
    total_tax: Decimal
    balance_due: Decimal
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "state": self.state,
            "taxable_income": str(self.taxable_income),
            "state_tax": str(self.state_tax),
            "local_tax": str(self.local_tax),
            "ptet_credit": str(self.ptet_credit),
            "total_tax": str(self.total_tax),
            "balance_due": str(self.balance_due),
            "trace": [t.as_dict() for t in self.trace],
            "flags": list(self.flags),
        }


def compute_state(si: StateInput, rates: RateTable) -> StateResult | None:
    st, y, fs = si.state, si.tax_year, si.filing_status
    if st not in STATES:
        return None
    t = Tracer(f"state.{st}")
    flags: list[str] = []
    std, std_a = rates.amount(y, "standard_deduction", fs, jurisdiction=st)
    itemized = si.itemized_excluding_income_taxes
    if st == "MD" and itemized > 0:
        thr, thr_a = rates.amount(y, "itemized_phaseout_threshold", fs, jurisdiction=st)
        pr, pr_a = rates.rate(y, "itemized_phaseout_rate", jurisdiction=st)
        reduction = max(si.federal_agi - thr, ZERO) * pr
        itemized = t.add(
            "itemized",
            "Maryland itemized deductions after phase-out",
            max(itemized - reduction, ZERO),
            "Federal itemized less income taxes, reduced by 7.5% of AGI over the threshold",
            f"{thr_a}; {pr_a}",
            itemized=si.itemized_excluding_income_taxes,
            reduction=cents(reduction),
        )
    deduction = t.add(
        "deduction",
        "Deduction (larger of standard or itemized)",
        max(std, itemized),
        "max(state standard deduction, itemized deductions without income taxes)",
        std_a,
        standard=std,
        itemized=itemized,
    )
    exemptions = ZERO
    if st == "VA":
        per, per_a = rates.amount(y, "personal_exemption", jurisdiction=st)
        count = (2 if fs == "mfj" else 1) + si.dependents
        exemptions = t.add(
            "exemptions",
            "Personal exemptions",
            per * count,
            "Exemption amount x (filers + dependents)",
            per_a,
            count=count,
            amount=per,
        )
    if st == "MD":
        flags.append("Maryland personal exemptions and state modifications are not modeled.")
    taxable = t.add(
        "taxable_income",
        "State taxable income",
        max(si.federal_agi - deduction - exemptions, ZERO),
        "Federal AGI - deduction - exemptions (no state additions or subtractions)",
        {
            "MD": "Md. Code, Tax-Gen. §10-203",
            "VA": "Va. Code §58.1-322",
            "DC": "D.C. Code §47-1803.02",
        }[st],
        federal_agi=si.federal_agi,
        deduction=deduction,
        exemptions=exemptions,
    )
    brackets = rates.brackets(y, "ordinary_bracket", fs, jurisdiction=st)
    tax = t.add(
        "income_tax",
        "State income tax",
        bracket_tax(taxable, brackets),
        "State rate schedule applied to taxable income",
        brackets[0].authority,
        taxable_income=taxable,
    )
    if st == "MD":
        thr, thr_a = rates.amount(y, "cg_surtax_agi_threshold", jurisdiction=st)
        if si.federal_agi > thr and si.net_capital_gain > 0:
            r, r_a = rates.rate(y, "cg_surtax_rate", jurisdiction=st)
            sur = t.add(
                "cg_surtax",
                "Maryland capital gains surtax",
                si.net_capital_gain * r,
                "Net capital gain x surtax rate when federal AGI exceeds the threshold",
                f"{r_a}; {thr_a}",
                net_capital_gain=si.net_capital_gain,
                rate=r,
            )
            tax = cents(tax + sur)
    local = ZERO
    if st == "MD":
        if si.local_rate_pct is None:
            flags.append("Maryland county tax rate not entered: local income tax is excluded.")
        else:
            local = t.add(
                "local_tax",
                "Maryland county income tax",
                taxable * si.local_rate_pct / Decimal(100),
                "Maryland taxable income x county rate entered",
                "Md. Code, Tax-Gen. §10-106 (rate set by county)",
                rate_pct=si.local_rate_pct,
            )
    credit = cents(si.ptet_credits.get(st, ZERO))
    if credit:
        pr_auth = rates.rate(y, "ptet_rate", jurisdiction=st)[1]
        t.add(
            "ptet_credit",
            "Credit for pass-through entity tax paid",
            credit,
            "Resident's share of PTET paid by the entity",
            pr_auth,
            credit=credit,
        )
        flags.append(
            f"{st} addition modification for PTET deducted at the entity level is not modeled."
        )
    for other, amt in si.ptet_credits.items():
        if other != st and amt:
            flags.append(
                f"PTET of {amt} paid to {other}: the {other} nonresident return and the resident "
                "credit for taxes paid to other states are not modeled."
            )
    total = t.add(
        "total_tax",
        "Total state and local tax",
        tax + local - credit,
        "State tax + local tax - PTET credit",
        "State return",
        state_tax=tax,
        local_tax=local,
        ptet_credit=credit,
    )
    due = t.add(
        "balance_due",
        "State balance due (refund if negative)",
        total - si.withholding - si.estimates_paid,
        "Total state tax - withholding - estimates paid",
        "State return",
        withholding=si.withholding,
        estimates_paid=si.estimates_paid,
    )
    return StateResult(st, taxable, tax, local, credit, total, due, t.lines, flags)
