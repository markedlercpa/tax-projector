"""Form 1040: W-2 wages (typed), K-1 ordinary income, partnership guaranteed payments,
self-employment tax (Schedule SE) and its deduction, standard deduction, simplified QBI
deduction (below threshold only), ordinary brackets, total federal tax.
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
    guaranteed_payments: Decimal = ZERO
    se_earnings: Decimal = ZERO  # partnership K-1 box 14 code A; zero for S corporations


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
    guaranteed_payments: Decimal
    se_tax: Decimal
    se_tax_deduction: Decimal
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


def self_employment_tax(
    inp: Form1040Input, rates: RateTable
) -> tuple[Decimal, Decimal, list[TraceLine], list[str]]:
    """Schedule SE on partnership self-employment earnings. Returns tax, deduction, trace, flags."""
    y = inp.tax_year
    se_total = cents(sum((k.se_earnings for k in inp.k1s), ZERO))
    if not any(k.se_earnings != ZERO for k in inp.k1s):
        return ZERO, ZERO, [], []
    trace: list[TraceLine] = []
    flags: list[str] = []
    factor, factor_auth = rates.rate(y, "se_net_earnings_factor")
    net = cents(max(se_total, ZERO) * factor)
    trace.append(
        TraceLine(
            key="1040.se_net_earnings",
            label="Net earnings from self-employment",
            value=net,
            rule="Self-employment earnings x net earnings factor",
            authority=factor_auth,
            inputs={"se_earnings": str(se_total), "factor": str(factor)},
        )
    )
    minimum, min_auth = rates.amount(y, "se_minimum_net_earnings")
    if net < minimum:
        tax = ZERO
        rule = "Net earnings below the minimum: no SE tax"
        inputs = {"net_earnings": str(net), "minimum": str(minimum)}
        auth = min_auth
    else:
        base, base_auth = rates.amount(y, "ss_wage_base")
        ss_rate, ss_auth = rates.rate(y, "se_ss_rate")
        med_rate, med_auth = rates.rate(y, "se_medicare_rate")
        if inp.filing_status == "single":
            room = max(base - inp.w2_wages, ZERO)
        else:
            room = base
            flags.append(
                "SE tax assumes one spouse earns all self-employment income and does not "
                "reduce the Social Security wage base by W-2 wages (Sec. 1402(b)(1)). "
                "Review when both spouses have SE income or W-2 wages."
            )
        ss = cents(min(net, room) * ss_rate)
        med = cents(net * med_rate)
        tax = cents(ss + med)
        rule = (
            "min(net earnings, wage base room) x Social Security rate "
            "+ net earnings x Medicare rate"
        )
        inputs = {
            "net_earnings": str(net),
            "wage_base": str(base),
            "wage_base_room": str(room),
            "ss_rate": str(ss_rate),
            "medicare_rate": str(med_rate),
            "social_security_part": str(ss),
            "medicare_part": str(med),
        }
        auth = f"{ss_auth}; {med_auth}; wage base: {base_auth}"
    trace.append(
        TraceLine(
            key="1040.se_tax",
            label="Self-employment tax",
            value=tax,
            rule=rule,
            authority=auth,
            inputs=inputs,
        )
    )
    if se_total < 0:
        flags.append("Net self-employment loss: no SE tax. Optional methods are not modeled.")
    ded_pct, ded_auth = rates.rate(y, "se_tax_deduction_pct")
    ded = cents(tax * ded_pct)
    trace.append(
        TraceLine(
            key="1040.se_tax_deduction",
            label="Deductible part of self-employment tax",
            value=ded,
            rule="Self-employment tax x deductible percentage",
            authority=ded_auth,
            inputs={"se_tax": str(tax), "pct": str(ded_pct)},
        )
    )
    return tax, ded, trace, flags


def compute_1040(inp: Form1040Input, rates: RateTable) -> Form1040Result:
    y, fs = inp.tax_year, inp.filing_status
    flags: list[str] = []
    checks: list[str] = []
    trace: list[TraceLine] = []

    k1_total = sum((k.ordinary_income for k in inp.k1s), ZERO)
    gp_total = cents(sum((k.guaranteed_payments for k in inp.k1s), ZERO))
    se_tax, se_ded, se_trace, se_flags = self_employment_tax(inp, rates)
    trace.extend(se_trace)
    flags.extend(se_flags)

    agi = cents(inp.w2_wages + k1_total + gp_total - se_ded)
    trace.append(
        TraceLine(
            key="1040.agi",
            label="Adjusted gross income",
            value=agi,
            rule=(
                "W-2 wages + K-1 ordinary income + guaranteed payments - deductible part of SE tax"
            ),
            authority="Sec. 61; Sec. 62(a)(1); Sec. 164(f); Sec. 702(a); Sec. 707(c); Sec. 1366(a)",
            inputs={
                "w2_wages": str(inp.w2_wages),
                "guaranteed_payments": str(gp_total),
                "se_tax_deduction": str(se_ded),
            }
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
    # QBI excludes guaranteed payments (Sec. 199A(c)(4)(B)) and is reduced by the deductible
    # part of SE tax attributable to the business income (Reg. 1.199A-3(b)(1)(vi)).
    se_total = sum((k.se_earnings for k in inp.k1s), ZERO)
    se_ordinary = sum((k.se_earnings - k.guaranteed_payments for k in inp.k1s), ZERO)
    se_ded_on_qbi = (
        cents(se_ded * max(se_ordinary, ZERO) / se_total) if se_total > 0 and se_ded > 0 else ZERO
    )
    qbi = k1_total - se_ded_on_qbi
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
                "k1_ordinary_income": str(k1_total),
                "se_deduction_attributable": str(se_ded_on_qbi),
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

    total = cents(tax + se_tax)
    trace.append(
        TraceLine(
            key="1040.total_federal_tax",
            label="Total federal tax",
            value=total,
            rule="Income tax + self-employment tax (no Additional Medicare, NIIT, AMT or credits)",
            authority="Form 1040 line 24; Schedule 2 line 4",
            inputs={"income_tax": str(tax), "se_tax": str(se_tax)},
        )
    )
    flags.append(
        "The 1040 excludes credits, AMT, NIIT (Sec. 1411) and "
        "Additional Medicare (Sec. 1401(b)(2); Sec. 3101(b)(2))."
    )
    return Form1040Result(
        taxpayer_id=inp.taxpayer_id,
        agi=agi,
        guaranteed_payments=gp_total,
        se_tax=se_tax,
        se_tax_deduction=se_ded,
        standard_deduction=cents(std),
        qbi_deduction=qbi_ded,
        taxable_income=taxable,
        income_tax=tax,
        total_federal_tax=total,
        trace=trace,
        flags=flags,
        checks=checks,
    )
