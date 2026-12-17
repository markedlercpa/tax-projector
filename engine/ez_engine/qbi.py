"""Qualified business income deduction (Sec. 199A) for one taxpayer.

Per business: 20% of QBI, limited above the threshold to the greater of 50% of W-2 wages or
25% of W-2 wages plus 2.5% of UBIA, with the reduction phased in over the phase-in range;
specified service businesses (SSTB) phase out over the same range. Negative QBI is netted
against positive QBI in proportion (Reg. 1.199A-1(d)(2)(iii)); a net loss carries forward
(Sec. 199A(c)(2)). The total is limited to 20% of taxable income less net capital gain
(Sec. 199A(a)(1)(B)), with the minimum deduction for active QBI (Sec. 199A(i)).
REIT dividends and PTP income are not modeled.
"""

from dataclasses import dataclass
from decimal import Decimal

from ez_engine.entity import QbiItem
from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import Tracer


@dataclass(frozen=True)
class QbiResult:
    deduction: Decimal
    carryforward: Decimal
    components: list[dict[str, str]]


def _combine(items: tuple[QbiItem, ...]) -> list[QbiItem]:
    by: dict[str, QbiItem] = {}
    for q in items:
        if q.business_id in by:
            p = by[q.business_id]
            by[q.business_id] = QbiItem(
                q.business_id,
                q.business_name,
                p.qbi + q.qbi,
                p.w2_wages + q.w2_wages,
                p.ubia + q.ubia,
                p.sstb or q.sstb,
                p.active or q.active,
            )
        else:
            by[q.business_id] = q
    return list(by.values())


def compute_qbi(
    t: Tracer,
    items: tuple[QbiItem, ...],
    ti_before_qbi: Decimal,
    net_capital_gain: Decimal,
    filing_status: str,
    tax_year: int,
    rates: RateTable,
    carryforward_in: Decimal,
    flags: list[str],
) -> QbiResult:
    y, fs = tax_year, filing_status
    biz = _combine(items)
    if not biz and not carryforward_in:
        t.add("qbi_deduction", "QBI deduction", ZERO, "No qualified business income", "Sec. 199A")
        return QbiResult(ZERO, ZERO, [])
    rate, rate_a = rates.rate(y, "qbi_rate")
    thr, thr_a = rates.amount(y, "qbi_threshold", fs)
    end, end_a = rates.amount(y, "qbi_phase_in_end", fs)
    w2_pct, w2_a = rates.rate(y, "qbi_w2_pct")
    alt_pct, _ = rates.rate(y, "qbi_w2_alt_pct")
    ubia_pct, ubia_a = rates.rate(y, "qbi_ubia_pct")
    span = end - thr
    over = min(max(ti_before_qbi - thr, ZERO), span)
    ratio = over / span if span > 0 else Decimal(1)

    positive = [q for q in biz if q.qbi > 0]
    negative_total = -sum((q.qbi for q in biz if q.qbi < 0), ZERO) + carryforward_in
    positive_total = sum((q.qbi for q in positive), ZERO)
    net = positive_total - negative_total
    t.add(
        "qbi_net",
        "Net qualified business income",
        net,
        "Positive QBI - negative QBI - prior-year QBI loss carryforward",
        "Sec. 199A(c)(2); Reg. 1.199A-1(d)(2)(iii)",
        positive=positive_total,
        negative=negative_total - carryforward_in,
        carryforward=carryforward_in,
    )
    if net <= 0:
        t.add(
            "qbi_deduction",
            "QBI deduction",
            ZERO,
            "Net QBI is zero or negative; the net loss carries forward",
            "Sec. 199A(c)(2)(B)",
        )
        if net < 0:
            flags.append(f"Net QBI loss of {-net} carries forward to next year (Sec. 199A(c)(2)).")
        return QbiResult(ZERO, cents(-net), [])

    components: list[dict[str, str]] = []
    combined = ZERO
    for q in positive:
        share_of_loss = negative_total * q.qbi / positive_total if positive_total else ZERO
        qbi, w2, ubia = q.qbi - share_of_loss, q.w2_wages, q.ubia
        applicable = Decimal(1)
        if q.sstb and ti_before_qbi > thr:
            applicable = Decimal(1) - ratio
            qbi, w2, ubia = qbi * applicable, w2 * applicable, ubia * applicable
        tentative = qbi * rate
        limit = max(w2 * w2_pct, w2 * alt_pct + ubia * ubia_pct)
        if ti_before_qbi <= thr:
            comp, how = tentative, "below threshold: 20% of QBI"
        elif ti_before_qbi >= end:
            comp, how = min(tentative, limit), "above phase-in range: lesser of 20% of QBI or limit"
        elif limit < tentative:
            comp = tentative - (tentative - limit) * ratio
            how = "in phase-in range: 20% of QBI reduced by the phase-in share of the excess"
        else:
            comp, how = tentative, "in phase-in range: wage and UBIA limit does not bind"
        if q.sstb and ti_before_qbi >= end:
            how = "specified service business above phase-in range: excluded"
        comp = cents(max(comp, ZERO))
        combined += comp
        t.add(
            f"qbi.{q.business_id}",
            f"QBI component: {q.business_name}",
            comp,
            how,
            f"Sec. 199A(b)(2), (b)(3), (d)(3); {rate_a}; {thr_a}; {end_a}; {w2_a}; {ubia_a}",
            qbi_after_netting=cents(q.qbi - share_of_loss),
            w2_wages=q.w2_wages,
            ubia=q.ubia,
            sstb=q.sstb,
            sstb_applicable_pct=applicable,
            taxable_income_before_qbi=ti_before_qbi,
            wage_ubia_limit=cents(limit),
        )
        components.append(
            {
                "business": q.business_name,
                "qbi": str(cents(qbi)),
                "w2_wages": str(q.w2_wages),
                "ubia": str(q.ubia),
                "sstb": str(q.sstb),
                "component": str(comp),
            }
        )
    income_limit = cents(max(ti_before_qbi - net_capital_gain, ZERO) * rate)
    deduction = min(combined, income_limit)
    rule = "Lesser of combined QBI amount or 20% of (taxable income - net capital gain)"
    active_qbi = sum((q.qbi for q in biz if q.active), ZERO)
    min_qbi, min_a = rates.amount(y, "qbi_min_qbi")
    min_ded, _ = rates.amount(y, "qbi_min_deduction")
    if active_qbi >= min_qbi and deduction < min_ded:
        deduction = min(min_ded, ti_before_qbi)
        rule += "; raised to the minimum deduction for active QBI"
    ded = t.add(
        "qbi_deduction",
        "QBI deduction",
        deduction,
        rule,
        f"Sec. 199A(a); Sec. 199A(i); {min_a}",
        combined_qbi_amount=combined,
        income_limit=income_limit,
        net_capital_gain=net_capital_gain,
        active_qbi=active_qbi,
    )
    flags.append(
        "QBI excludes REIT dividends, PTP income, aggregation elections and the reduction of "
        "QBI for the SE health insurance and retirement deductions (Reg. 1.199A-3(b)(1)(vi))."
    )
    return QbiResult(ded, ZERO, components)
