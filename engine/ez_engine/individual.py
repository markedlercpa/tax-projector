"""Form 1040, Slice 1 scope: W-2 wages (typed), K-1 ordinary income, standard deduction,
simplified QBI deduction (below threshold only), ordinary brackets, total federal tax.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ez_engine.money import ZERO, cents
from ez_engine.rates import Bracket, RateTable
from ez_engine.trace import TraceLine


@dataclass(frozen=True)
class K1Income:
    entity_id: str
    entity_name: str
    ordinary_income: Decimal


@dataclass(frozen=True)
class Form1040Input:
    taxpayer_id: str
    taxpayer_name: str
    tax_year: int
    filing_status: str  # mfj, single
    w2_wages: Decimal
    k1s: tuple[K1Income, ...]


@dataclass(frozen=True)
class Form1040Result:
    taxpayer_id: str
    agi: Decimal
    standard_deduction: Decimal
    qbi_deduction: Decimal
    taxable_income: Decimal
    income_tax: Decimal
    total_federal_tax: Decimal
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)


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


def bracket_tax_check(taxable: Decimal, brackets: list[Bracket]) -> Decimal:
    """Independent check routine: top bracket reached, plus cumulative tax below it."""
    if taxable <= 0:
        return ZERO
    idx = max(i for i, b in enumerate(brackets) if taxable > b.floor)
    below = ZERO
    for i in range(idx):
        below += (brackets[i + 1].floor - brackets[i].floor) * brackets[i].rate
    return cents(below + (taxable - brackets[idx].floor) * brackets[idx].rate)


def compute_1040(inp: Form1040Input, rates: RateTable) -> Form1040Result:
    y, fs = inp.tax_year, inp.filing_status
    flags: list[str] = []
    checks: list[str] = []
    trace: list[TraceLine] = []

    k1_total = sum((k.ordinary_income for k in inp.k1s), ZERO)
    agi = cents(inp.w2_wages + k1_total)
    trace.append(
        TraceLine(
            key="1040.agi",
            label="Adjusted gross income",
            value=agi,
            rule="W-2 wages + K-1 ordinary income",
            authority="Sec. 61; Sec. 62; Sec. 1366(a)",
            inputs={"w2_wages": str(inp.w2_wages)}
            | {f"k1_{k.entity_name}": str(k.ordinary_income) for k in inp.k1s},
        )
    )

    std, std_auth = rates.amount(y, "standard_deduction", fs)
    trace.append(
        TraceLine(
            key="1040.standard_deduction",
            label="Standard deduction",
            value=cents(std),
            rule=f"Standard deduction for filing status {fs}",
            authority=std_auth,
            inputs={"filing_status": fs},
        )
    )
    ti_before_qbi = cents(max(agi - std, ZERO))
    trace.append(
        TraceLine(
            key="1040.ti_before_qbi",
            label="Taxable income before QBI deduction",
            value=ti_before_qbi,
            rule="max(AGI - standard deduction, 0)",
            authority="Sec. 63(a); Sec. 199A(e)(1)",
            inputs={"agi": str(agi), "standard_deduction": str(std)},
        )
    )

    qbi_rate, qbi_auth = rates.rate(y, "qbi_rate")
    threshold, thr_auth = rates.amount(y, "qbi_threshold", fs)
    qbi = k1_total
    if qbi <= 0:
        qbi_ded = ZERO
        qbi_rule = "QBI is zero or negative: no deduction (loss carryforward not modeled)"
        if qbi < 0:
            flags.append("Negative QBI: Sec. 199A(c)(2) carryforward not modeled in Slice 1.")
    elif ti_before_qbi > threshold:
        qbi_ded = ZERO
        qbi_rule = (
            "Taxable income above threshold: W-2 wage and UBIA limits not modeled in Slice 1, "
            "deduction not applied"
        )
        flags.append(
            "QBI deduction not computed: taxable income is above the Sec. 199A(e)(2) threshold."
        )
    else:
        qbi_ded = cents(min(qbi * qbi_rate, ti_before_qbi * qbi_rate))
        qbi_rule = "lesser of QBI x rate or taxable income before QBI x rate (no net capital gain)"
    flags.append(
        "QBI deduction is simplified: below-threshold formula only, no SSTB, W-2 wage, UBIA, "
        "REIT or PTP components."
    )
    trace.append(
        TraceLine(
            key="1040.qbi_deduction",
            label="QBI deduction (simplified)",
            value=qbi_ded,
            rule=qbi_rule,
            authority=f"{qbi_auth}; threshold: {thr_auth}",
            inputs={
                "qbi": str(qbi),
                "rate": str(qbi_rate),
                "threshold": str(threshold),
                "ti_before_qbi": str(ti_before_qbi),
            },
        )
    )

    taxable = cents(max(ti_before_qbi - qbi_ded, ZERO))
    trace.append(
        TraceLine(
            key="1040.taxable_income",
            label="Taxable income",
            value=taxable,
            rule="Taxable income before QBI - QBI deduction",
            authority="Sec. 63",
            inputs={"ti_before_qbi": str(ti_before_qbi), "qbi_deduction": str(qbi_ded)},
        )
    )

    brackets = rates.brackets(y, "ordinary_bracket", fs)
    tax = bracket_tax(taxable, brackets)
    trace.append(
        TraceLine(
            key="1040.income_tax",
            label="Income tax (ordinary brackets)",
            value=tax,
            rule="Rate schedule applied to taxable income (tax table not applied)",
            authority=brackets[0].authority,
            inputs={"taxable_income": str(taxable)}
            | {f"bracket_{i + 1}": f"{b.rate} over {b.floor}" for i, b in enumerate(brackets)},
        )
    )
    check = bracket_tax_check(taxable, brackets)
    if abs(check - tax) > 1:
        checks.append(f"Independent bracket check differs by {check - tax}")

    total = tax
    trace.append(
        TraceLine(
            key="1040.total_federal_tax",
            label="Total federal tax",
            value=total,
            rule="Income tax (Slice 1: no SE tax, Additional Medicare, NIIT, AMT or credits)",
            authority="Form 1040 line 24",
            inputs={"income_tax": str(tax)},
        )
    )
    flags.append(
        "Slice 1 1040 excludes credits, AMT, NIIT (Sec. 1411) and "
        "Additional Medicare (Sec. 3101(b)(2))."
    )
    return Form1040Result(
        taxpayer_id=inp.taxpayer_id,
        agi=agi,
        standard_deduction=cents(std),
        qbi_deduction=qbi_ded,
        taxable_income=taxable,
        income_tax=tax,
        total_federal_tax=total,
        trace=trace,
        flags=flags,
        checks=checks,
    )
