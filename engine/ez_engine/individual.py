"""Form 1040 for business owners.

Income: W-2 wages (less elective deferrals), K-1s and Schedule C from every entity the
taxpayer owns directly or through other entities, interest, dividends, capital gains (net
loss limit), rental and other income. Loss limits: basis and at-risk (owner inputs), passive
activity (Sec. 469) and excess business loss (Sec. 461(l)). Adjustments: deductible SE tax,
SE health insurance, HSA and SE retirement contributions. Deductions: standard or itemized
(SALT cap with phase-down, mortgage interest, charitable with the 0.5% floor and 60% limit,
medical over 7.5% of AGI, Sec. 68 reduction), the non-itemizer charitable deduction and the
QBI deduction. Taxes: ordinary rates with the qualified dividend and capital gain worksheet,
AMT, self-employment tax, Additional Medicare tax and NIIT. Credits: child tax credit
(nonrefundable and refundable parts) and the research credit from K-1s. Then the resident
state return, the estimated tax safe harbor and quarterly schedule, and retirement room.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from ez_engine.entity import Flow
from ez_engine.money import ZERO, cents
from ez_engine.qbi import compute_qbi
from ez_engine.rates import Bracket, RateTable
from ez_engine.state import StateInput, StateResult, bracket_tax, compute_state
from ez_engine.trace import TraceLine, Tracer

__all__ = ["Form1040Input", "Form1040Result", "bracket_tax", "bracket_tax_check", "compute_1040"]


@dataclass(frozen=True)
class Form1040Input:
    taxpayer_id: str
    taxpayer_name: str
    tax_year: int
    filing_status: str  # mfj, single, mfs, hoh
    w2_wages: Decimal
    flows: tuple[Flow, ...] = ()
    state: str = ""
    inputs: Mapping[str, Decimal] = field(default_factory=dict)
    owner_inputs: Mapping[str, Mapping[str, Decimal]] = field(default_factory=dict)


@dataclass(frozen=True)
class Form1040Result:
    taxpayer_id: str
    lines: dict[str, Decimal]
    state: StateResult | None
    estimates: list[dict[str, str]]
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    qbi_components: list[dict[str, str]] = field(default_factory=list)

    @property
    def total_federal_tax(self) -> Decimal:
        return self.lines["total_federal_tax"]

    @property
    def total_tax(self) -> Decimal:
        return self.lines["total_tax"]

    def as_dict(self) -> dict[str, object]:
        return {
            "taxpayer_id": self.taxpayer_id,
            **{k: str(v) for k, v in self.lines.items()},
            "state_return": self.state.as_dict() if self.state else None,
            "estimates": self.estimates,
            "qbi_components": self.qbi_components,
            "trace": [t.as_dict() for t in self.trace],
            "flags": list(self.flags),
            "checks": list(self.checks),
        }


def bracket_tax_check(taxable: Decimal, brackets: list[Bracket]) -> Decimal:
    """Independent check routine: top bracket reached, plus cumulative tax below it."""
    if taxable <= 0:
        return ZERO
    idx = max(i for i, b in enumerate(brackets) if taxable > b.floor)
    below = ZERO
    for i in range(idx):
        below += (brackets[i + 1].floor - brackets[i].floor) * brackets[i].rate
    return cents(below + (taxable - brackets[idx].floor) * brackets[idx].rate)


def stacked_tax(start: Decimal, amount: Decimal, brackets: list[Bracket]) -> Decimal:
    """Tax on ``amount`` of income stacked on top of ``start`` (capital gain worksheet)."""
    if amount <= 0:
        return ZERO
    return cents(bracket_tax(start + amount, brackets) - bracket_tax(start, brackets))


def business_day(d: date) -> date:
    """Next business day when a due date falls on a weekend (Sec. 7503)."""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def compute_1040(inp: Form1040Input, rates: RateTable) -> Form1040Result:
    y, fs = inp.tax_year, inp.filing_status
    t = Tracer("1040")
    flags: list[str] = []
    checks: list[str] = []
    inputs = inp.inputs

    def i(key: str) -> Decimal:
        return inputs.get(key, ZERO)

    age50 = i("age_50_or_over") > 0
    flows = inp.flows

    # Wages and elective deferrals.
    w2 = inp.w2_wages
    def_limit, def_a = rates.amount(y, "deferral_limit")
    catch, catch_a = rates.amount(y, "catch_up_limit")
    total_def_limit = def_limit + (catch if age50 else ZERO)
    deferrals = i("elective_deferrals")
    allowed_def = min(deferrals, total_def_limit, w2)
    if deferrals > allowed_def:
        flags.append(
            f"Elective deferrals of {deferrals} exceed the limit of {allowed_def}; the excess is "
            "taxable and must be distributed by April 15 (Sec. 402(g))."
        )
    wages = t.add(
        "wages",
        "Wages (W-2 box 1)",
        w2 - allowed_def,
        "W-2 wages - elective deferrals within the Sec. 402(g) limit",
        f"Sec. 61(a)(1); Sec. 402(g); {def_a}; catch-up: {catch_a}",
        w2_wages=w2,
        deferrals=deferrals,
        limit=total_def_limit,
    )

    # Pass-through income by activity, after basis and at-risk limits.
    nonpassive_business = ZERO
    passive = ZERO
    gp_total = ZERO
    suspended_basis = ZERO
    for f in flows:
        gp_total += f.guaranteed_payments
        amount = f.ordinary_income
        oi = inp.owner_inputs.get(f.source_id, {})
        prior = oi.get("prior_suspended_loss", ZERO)
        if amount < 0 or prior > 0:
            loss = max(-amount, ZERO) + prior
            allowed_loss = loss
            basis = oi.get("beginning_basis")
            at_risk = oi.get("at_risk_amount")
            income_items = max(amount, ZERO) + max(
                f.interest + f.ordinary_dividends + f.lt_capital_gain + f.st_capital_gain, ZERO
            )
            basis_limit = oi.get("basis_loss_limit")
            if basis_limit is not None:
                allowed_loss = min(allowed_loss, max(basis_limit, ZERO))
            elif basis is not None:
                allowed_loss = min(allowed_loss, max(basis + income_items, ZERO))
            if at_risk is not None:
                allowed_loss = min(allowed_loss, max(at_risk + income_items, ZERO))
            net = max(amount, ZERO) - allowed_loss
            if basis is None and at_risk is None and amount < 0:
                flags.append(
                    f"Loss from {f.source_name} is allowed without a basis or at-risk test; "
                    "enter beginning basis on the owner inputs (Sec. 1366(d); Sec. 704(d); "
                    "Sec. 465)."
                )
            if allowed_loss < loss:
                suspended_basis += loss - allowed_loss
            t.add(
                f"k1_after_basis.{f.source_id}",
                f"{f.source_name}: income (loss) after basis and at-risk limits",
                net,
                "K-1 ordinary income, with loss plus prior suspended loss limited to basis and "
                "amount at risk",
                "Sec. 1366(d)(1); Sec. 704(d); Sec. 465(a)",
                ordinary_income=amount,
                prior_suspended=prior,
                basis=basis if basis is not None else "not tested",
                at_risk=at_risk if at_risk is not None else "not tested",
                allowed_loss=allowed_loss,
            )
            amount = net
        if f.material_participation:
            nonpassive_business += amount
        else:
            passive += amount
    if suspended_basis:
        flags.append(
            f"Losses of {cents(suspended_basis)} are suspended by basis or at-risk limits and "
            "carry forward."
        )

    rental = i("rental_income") + sum((f.rental_income for f in flows), ZERO)
    prior_passive = i("prior_passive_loss")
    passive_net = passive + rental - prior_passive
    passive_included = max(passive_net, ZERO)
    if passive_net < 0:
        flags.append(
            f"Passive losses of {cents(-passive_net)} are suspended (Sec. 469). The $25,000 "
            "rental allowance for active participation (Sec. 469(i)) and real estate "
            "professional status are not modeled."
        )
    if passive or rental or prior_passive:
        t.add(
            "passive_income",
            "Passive income included (rental and non-material-participation K-1s)",
            passive_included,
            "Passive K-1 income + rental - prior suspended passive losses; net loss suspended",
            "Sec. 469(a), (b), (c)(2)",
            passive_k1=passive,
            rental=rental,
            prior_suspended=prior_passive,
        )

    # Excess business loss.
    ebl_thr, ebl_a = rates.amount(y, "ebl_threshold", fs)
    ebl_disallowed = ZERO
    business_net = nonpassive_business + gp_total
    if business_net < -ebl_thr:
        ebl_disallowed = t.add(
            "excess_business_loss",
            "Excess business loss disallowed (becomes NOL)",
            -business_net - ebl_thr,
            "Net nonpassive business loss in excess of the threshold",
            f"Sec. 461(l); {ebl_a}",
            business_net=business_net,
            threshold=ebl_thr,
        )
        flags.append(f"Excess business loss of {ebl_disallowed} carries forward as an NOL.")

    # Self-employment tax.
    se_earnings = sum((f.se_earnings for f in flows), ZERO)
    se_tax = ZERO
    se_ded = ZERO
    net_se = ZERO
    if se_earnings > 0:
        factor, fa = rates.rate(y, "se_net_earnings_factor")
        net_se = t.add(
            "se_net_earnings",
            "Net earnings from self-employment",
            se_earnings * factor,
            "Self-employment earnings x net earnings factor",
            fa,
            se_earnings=se_earnings,
            factor=factor,
        )
        minimum, ma = rates.amount(y, "se_minimum_net_earnings")
        if net_se >= minimum:
            base, ba = rates.amount(y, "ss_wage_base")
            ss_rate, sa = rates.rate(y, "se_ss_rate")
            med_rate, mra = rates.rate(y, "se_medicare_rate")
            room = max(base - w2, ZERO)
            ss = cents(min(net_se, room) * ss_rate)
            med = cents(net_se * med_rate)
            se_tax = t.add(
                "se_tax",
                "Self-employment tax",
                ss + med,
                "min(net earnings, wage base - W-2 wages) x SS rate + net earnings x Medicare rate",
                f"Sec. 1401(a), (b)(1); Sec. 1402(b)(1); {sa}; {mra}; wage base: {ba}",
                net_earnings=net_se,
                wage_base_room=room,
                social_security=ss,
                medicare=med,
            )
            if fs == "mfj" and w2 > 0:
                flags.append(
                    "SE tax assumes the W-2 wages and self-employment income belong to the "
                    "same spouse (Sec. 1402(b)(1)). Review when each spouse has earnings."
                )
        else:
            t.add("se_tax", "Self-employment tax", ZERO, "Below the minimum net earnings", ma)
        pct, pa = rates.rate(y, "se_tax_deduction_pct")
        se_ded = t.add(
            "se_tax_deduction",
            "Deductible part of self-employment tax",
            se_tax * pct,
            "SE tax x deductible percentage",
            f"Sec. 164(f); {pa}",
            se_tax=se_tax,
        )
    elif se_earnings < 0:
        flags.append("Net self-employment loss: no SE tax. Optional methods are not modeled.")

    # Additional Medicare tax.
    am_rate, ama = rates.rate(y, "addl_medicare_rate")
    am_thr, amt_a = rates.amount(y, "addl_medicare_threshold", fs)
    am_wages = max(w2 - am_thr, ZERO)
    am_se = max(net_se - max(am_thr - w2, ZERO), ZERO)
    addl_medicare = t.add(
        "additional_medicare",
        "Additional Medicare tax",
        (am_wages + am_se) * am_rate,
        "Rate x (wages over threshold + SE earnings over the threshold left after wages)",
        f"Sec. 1401(b)(2); Sec. 3101(b)(2); {ama}; {amt_a}",
        wages_over=am_wages,
        se_over=am_se,
    )

    # SE retirement, SE health insurance, HSA.
    earned_se = max(net_se - se_ded, ZERO)
    se_ret_contrib = i("self_employed_retirement")
    se_ret = ZERO
    se_ret_cap = ZERO
    if se_ret_contrib or earned_se:
        dc_limit, dca = rates.amount(y, "dc_annual_limit")
        comp_limit, cla = rates.amount(y, "comp_limit")
        emp_pct, epa = rates.rate(y, "employer_contrib_pct")
        employer_max = min(earned_se, comp_limit) * emp_pct / (1 + emp_pct)
        deferral_room = max(total_def_limit - allowed_def, ZERO)
        se_ret_cap = cents(
            min(dc_limit + (catch if age50 else ZERO), employer_max + deferral_room, earned_se)
        )
        se_ret = t.add(
            "se_retirement",
            "SEP / solo 401(k) deduction",
            min(se_ret_contrib, se_ret_cap),
            "Lesser of contribution or employer share of earned income plus deferral room, "
            "within the annual addition limit",
            f"Sec. 404(a)(8); Sec. 415(c); Sec. 401(a)(17); {dca}; {cla}; {epa}",
            contribution=se_ret_contrib,
            earned_income=earned_se,
            cap=se_ret_cap,
        )
        if se_ret_contrib > se_ret:
            flags.append(
                f"Self-employed retirement contribution exceeds the {se_ret_cap} limit; the "
                "excess is not deducted (Sec. 4972 excise may apply)."
            )
    premiums = i("se_health_insurance")
    se_health = ZERO
    if premiums:
        earned_for_health = max(earned_se - se_ret, ZERO) + w2
        se_health = t.add(
            "se_health",
            "Self-employed health insurance deduction",
            min(premiums, earned_for_health),
            "Premiums limited to earned income from the business (2% S corporation "
            "shareholders: premiums must be in W-2 wages)",
            "Sec. 162(l); Sec. 1372",
            premiums=premiums,
            earned_income=earned_for_health,
        )
    hsa_in = i("hsa_contribution")
    hsa = ZERO
    if hsa_in:
        key = "hsa_limit_family" if i("hsa_family_coverage") > 0 else "hsa_limit_self"
        lim, la = rates.amount(y, key)
        hsa = t.add(
            "hsa",
            "HSA deduction",
            min(hsa_in, lim),
            "Contribution limited to the coverage limit (age 55 catch-up not modeled)",
            f"Sec. 223(b); {la}",
            contribution=hsa_in,
            limit=lim,
        )

    # Investment income.
    interest = cents(i("interest_income") + sum((f.interest for f in flows), ZERO))
    ord_div = cents(i("ordinary_dividends") + sum((f.ordinary_dividends for f in flows), ZERO))
    q_div = cents(i("qualified_dividends") + sum((f.qualified_dividends for f in flows), ZERO))
    if q_div > ord_div:
        checks.append("Qualified dividends exceed ordinary dividends; capped at ordinary.")
        q_div = ord_div
    st = i("st_capital_gain") + sum((f.st_capital_gain for f in flows), ZERO)
    lt = i("lt_capital_gain") + sum((f.lt_capital_gain for f in flows), ZERO)
    net_cap = st + lt
    cap_included = net_cap
    if net_cap < 0:
        cl, cl_a = rates.amount(y, "capital_loss_limit", fs)
        cap_included = -min(-net_cap, cl)
        flags.append(
            f"Capital loss carryforward of {cents(-net_cap + cap_included)} (Sec. 1212(b))."
        )
        t.add(
            "capital_gain",
            "Capital loss allowed",
            cap_included,
            "Net capital loss limited against ordinary income",
            f"Sec. 1211(b); {cl_a}",
            short_term=st,
            long_term=lt,
        )
    elif net_cap:
        t.add(
            "capital_gain",
            "Net capital gain (loss)",
            cap_included,
            "Short-term + long-term capital gain",
            "Sec. 1222",
            short_term=st,
            long_term=lt,
        )
    net_capital_gain = cents(max(min(lt, net_cap), ZERO))
    other = i("other_income")

    total_income = t.add(
        "total_income",
        "Total income",
        wages
        + interest
        + ord_div
        + cap_included
        + nonpassive_business
        + gp_total
        + passive_included
        + ebl_disallowed
        + other,
        "Wages + interest + dividends + capital gain + nonpassive business income + "
        "guaranteed payments + passive income + excess business loss add-back + other",
        "Sec. 61; Form 1040 line 9",
        wages=wages,
        interest=interest,
        dividends=ord_div,
        capital_gain=cap_included,
        business=nonpassive_business,
        guaranteed_payments=gp_total,
        passive=passive_included,
        excess_business_loss=ebl_disallowed,
        other=other,
    )
    adjustments = cents(se_ded + se_health + hsa + se_ret)
    agi = t.add(
        "agi",
        "Adjusted gross income",
        total_income - adjustments,
        "Total income - deductible SE tax - SE health - HSA - SE retirement",
        "Sec. 62(a); Form 1040 line 11",
        total_income=total_income,
        se_tax_deduction=se_ded,
        se_health=se_health,
        hsa=hsa,
        se_retirement=se_ret,
    )
    pos_agi = max(agi, ZERO)

    # Itemized deductions other than income taxes (state returns use these).
    char_cash = cents(i("charitable_cash") + sum((f.charitable for f in flows), ZERO))
    floor_pct, fpa = rates.rate(y, "charitable_floor_pct")
    lim_pct, lpa = rates.rate(y, "charitable_cash_limit_pct")
    char_item = cents(min(max(char_cash - pos_agi * floor_pct, ZERO), pos_agi * lim_pct))
    if char_cash > char_item + cents(pos_agi * floor_pct):
        flags.append("Charitable contributions over 60% of AGI carry forward 5 years.")
    med_pct, mpa = rates.rate(y, "medical_floor_pct")
    medical = cents(max(i("medical_expenses") - pos_agi * med_pct, ZERO))
    mortgage = i("mortgage_interest")
    property_taxes = i("real_estate_taxes") + i("personal_property_taxes")
    other_itemized = cents(mortgage + char_item + medical)

    # Resident state return.
    ptet: dict[str, Decimal] = {}
    for f in flows:
        for s, amt in f.ptet:
            ptet[s] = ptet.get(s, ZERO) + amt
    state_res = compute_state(
        StateInput(
            state=inp.state,
            tax_year=y,
            filing_status=fs,
            federal_agi=agi,
            itemized_excluding_income_taxes=cents(other_itemized + property_taxes),
            net_capital_gain=net_capital_gain,
            dependents=int(i("children_under_17")),
            local_rate_pct=inputs.get("local_tax_rate"),
            ptet_credits=ptet,
            withholding=i("state_withholding"),
            estimates_paid=i("state_estimates_paid"),
        ),
        rates,
    )
    if inp.state == "other":
        flags.append("Resident state other than MD, VA or DC: state tax is not modeled.")
    elif not inp.state:
        flags.append("No resident state entered: state tax is not computed.")
    state_income_tax = (state_res.total_tax + state_res.ptet_credit) if state_res else ZERO

    # SALT.
    salt_paid = cents(max(state_income_tax, ZERO) + property_taxes)
    cap, capa = rates.amount(y, "salt_cap", fs)
    p_thr, pta = rates.amount(y, "salt_phaseout_threshold", fs)
    p_rate, pra = rates.rate(y, "salt_phaseout_rate")
    floor, fla = rates.amount(y, "salt_floor", fs)
    cap_eff = max(cap - max(agi - p_thr, ZERO) * p_rate, floor)
    salt = t.add(
        "salt",
        "State and local taxes deducted",
        min(salt_paid, cap_eff),
        "Lesser of taxes paid or the cap reduced by 30% of MAGI over the threshold (not below "
        "the floor). State income tax is this year's projected liability.",
        f"Sec. 164(b)(6), (b)(7); {capa}; {pta}; {pra}; {fla}",
        state_income_tax=state_income_tax,
        property_taxes=property_taxes,
        cap_after_phase_down=cents(cap_eff),
    )
    itemized_pre = cents(salt + other_itemized)
    brackets = rates.brackets(y, "ordinary_bracket", fs)
    top_floor = brackets[-1].floor
    num, na = rates.amount(y, "sec68_numerator")
    den, _ = rates.amount(y, "sec68_denominator")
    sec68 = cents(min(itemized_pre, max(agi - top_floor, ZERO)) * num / den)
    itemized = t.add(
        "itemized",
        "Itemized deductions",
        itemized_pre - sec68,
        "SALT + mortgage interest + charitable (over 0.5% of AGI, up to 60%) + medical over "
        "7.5% of AGI - Sec. 68 reduction (2/37 of the lesser of itemized deductions or income "
        "in the top bracket, measured on AGI)",
        f"Sec. 63(d); Sec. 163(h); Sec. 170(b)(1); Sec. 213(a); Sec. 68; {fpa}; {lpa}; {mpa}; {na}",
        salt=salt,
        mortgage_interest=mortgage,
        charitable=char_item,
        medical=medical,
        sec68_reduction=sec68,
    )
    std, std_a = rates.amount(y, "standard_deduction", fs)
    itemizing = itemized > std
    deduction = t.add(
        "deduction",
        "Itemized deductions" if itemizing else "Standard deduction",
        itemized if itemizing else std,
        "Larger of standard or itemized deductions",
        f"Sec. 63(b), (c), (d); {std_a}",
        standard=std,
        itemized=itemized,
    )
    nonitem_char = ZERO
    if not itemizing and char_cash:
        na_amt, naa = rates.amount(y, "charitable_nonitemizer", fs)
        nonitem_char = t.add(
            "nonitemizer_charitable",
            "Charitable deduction for non-itemizers",
            min(char_cash, na_amt),
            "Cash gifts to public charities up to the limit",
            f"Sec. 170(p); {naa}",
            cash=char_cash,
        )
    if mortgage:
        flags.append(
            "Mortgage interest is deducted in full; the acquisition debt limit is not tested."
        )
    flags.append(
        "Deductions for seniors, tips, overtime and car loan interest (P.L. 119-21) are not "
        "modeled."
    )

    ti_before_qbi = t.add(
        "ti_before_qbi",
        "Taxable income before QBI deduction",
        max(agi - deduction - nonitem_char, ZERO),
        "AGI - deduction - non-itemizer charitable",
        "Sec. 63(a); Sec. 199A(e)(1)",
    )
    qbi_items = tuple(q for f in flows for q in f.qbi_items)
    pref_income = cents(q_div + net_capital_gain)
    qres = compute_qbi(
        t, qbi_items, ti_before_qbi, pref_income, fs, y, rates, i("qbi_loss_carryforward"), flags
    )
    taxable = t.add(
        "taxable_income",
        "Taxable income",
        max(ti_before_qbi - qres.deduction, ZERO),
        "Taxable income before QBI - QBI deduction",
        "Sec. 63; Form 1040 line 15",
        qbi_deduction=qres.deduction,
    )

    # Regular tax with the capital gain worksheet.
    pref = min(taxable, pref_income)
    ordinary_ti = taxable - pref
    cg_br = rates.brackets(y, "cg_bracket", fs)
    ord_tax = bracket_tax(ordinary_ti, brackets)
    cg_tax = stacked_tax(ordinary_ti, pref, cg_br)
    all_ordinary = bracket_tax(taxable, brackets)
    regular = t.add(
        "income_tax",
        "Income tax",
        min(ord_tax + cg_tax, all_ordinary),
        "Ordinary rates on ordinary income + 0/15/20% rates on qualified dividends and net "
        "capital gain stacked on top (capital gain worksheet)",
        f"Sec. 1(j); Sec. 1(h); {brackets[0].authority}; {cg_br[0].authority}",
        ordinary_income=ordinary_ti,
        preferential_income=pref,
        ordinary_tax=ord_tax,
        capital_gain_tax=cg_tax,
    )
    check = bracket_tax_check(ordinary_ti, brackets)
    if abs(check - ord_tax) > 1:
        checks.append(f"Independent bracket check differs by {check - ord_tax}")
    if pref:
        flags.append("Unrecaptured Sec. 1250 gain (25%) and collectibles (28%) are not separated.")

    # AMT.
    amti = cents(taxable + (salt if itemizing else deduction) + i("iso_bargain_element"))
    ex, exa = rates.amount(y, "amt_exemption", fs)
    ex_thr, etha = rates.amount(y, "amt_phaseout_threshold", fs)
    ex_rate, era = rates.rate(y, "amt_phaseout_rate")
    exemption = max(ex - max(amti - ex_thr, ZERO) * ex_rate, ZERO)
    amt_base = max(amti - exemption, ZERO)
    amt_pref = min(amt_base, pref)
    amt_br = rates.brackets(y, "amt_bracket", fs)
    tmt = cents(
        bracket_tax(amt_base - amt_pref, amt_br) + stacked_tax(amt_base - amt_pref, amt_pref, cg_br)
    )
    amt = t.add(
        "amt",
        "Alternative minimum tax",
        max(tmt - regular, ZERO),
        "Tentative minimum tax on (AMTI - exemption) - regular tax; AMTI adds back SALT or "
        "the standard deduction and the ISO spread",
        f"Sec. 55(a), (b), (d); Sec. 56(b)(1)(A), (E); Sec. 56(b)(3); {exa}; {etha}; {era}; "
        f"{amt_br[0].authority}",
        amti=amti,
        exemption=cents(exemption),
        tentative_minimum_tax=tmt,
        regular_tax=regular,
    )

    # NIIT.
    excluded_gain = min(max(i("niit_excluded_gain"), ZERO), max(cap_included, ZERO))
    nii = cents(interest + ord_div + max(cap_included, ZERO) - excluded_gain + passive_included)
    n_rate, nra = rates.rate(y, "niit_rate")
    n_thr, nta = rates.amount(y, "niit_threshold", fs)
    niit = t.add(
        "niit",
        "Net investment income tax",
        min(nii, max(agi - n_thr, ZERO)) * n_rate,
        "Rate x lesser of net investment income or MAGI over the threshold",
        f"Sec. 1411; Sec. 1411(c)(4); {nra}; {nta}",
        net_investment_income=nii,
        excluded_active_gain=excluded_gain,
        agi=agi,
        threshold=n_thr,
    )

    # Credits.
    kids = int(i("children_under_17"))
    ctc_used = ZERO
    actc = ZERO
    if kids:
        per, pa = rates.amount(y, "ctc_amount")
        thr, ta = rates.amount(y, "ctc_phaseout_threshold", fs)
        step, _ = rates.amount(y, "ctc_phaseout_step")
        per_step, _ = rates.amount(y, "ctc_phaseout_per_step")
        steps = (max(agi - thr, ZERO) / step).to_integral_value(rounding=ROUND_CEILING)
        ctc = max(per * kids - steps * per_step, ZERO)
        ctc_used = t.add(
            "ctc",
            "Child tax credit (nonrefundable)",
            min(ctc, regular + amt),
            "Children x credit, reduced per $1,000 of MAGI over the threshold, up to tax",
            f"Sec. 24(a), (b); {pa}; {ta}",
            children=kids,
            credit_before_limit=ctc,
        )
        ref_max, rma = rates.amount(y, "ctc_refundable_max")
        floor_e, fea = rates.amount(y, "actc_earned_floor")
        actc_rate, ara = rates.rate(y, "actc_rate")
        earned = wages + earned_se
        actc = t.add(
            "actc",
            "Additional child tax credit (refundable)",
            min(ctc - ctc_used, ref_max * kids, max(earned - floor_e, ZERO) * actc_rate),
            "Lesser of unused credit, refundable cap per child or 15% of earned income over "
            "the floor",
            f"Sec. 24(d), (h)(5); {rma}; {fea}; {ara}",
            earned_income=earned,
        )
        flags.append("Child tax credit assumes each child has a valid SSN (Sec. 24(h)(7)).")
    rd = sum((f.rd_credit for f in flows), ZERO)
    rd_used = ZERO
    if rd:
        rd_used = t.add(
            "rd_credit",
            "Research credit used",
            min(rd, max(regular + amt - ctc_used - tmt, ZERO)),
            "Credit limited to net income tax over tentative minimum tax",
            "Sec. 38(c)(1); Sec. 41",
            credit=rd,
            tentative_minimum_tax=tmt,
        )
        flags.append(
            "Research credit limit omits the 25% test above $25,000 and the eligible small "
            "business AMT offset (Sec. 38(c)(4)(B)); unused credit carries forward."
        )

    total = t.add(
        "total_federal_tax",
        "Total federal tax",
        regular + amt - ctc_used - rd_used + se_tax + addl_medicare + niit - actc,
        "Income tax + AMT - credits + SE tax + Additional Medicare + NIIT - refundable credits",
        "Form 1040 lines 16-24; Schedule 2",
        income_tax=regular,
        amt=amt,
        credits=ctc_used + rd_used,
        se_tax=se_tax,
        additional_medicare=addl_medicare,
        niit=niit,
        refundable=actc,
    )

    # Estimated tax.
    withholding = i("federal_withholding")
    paid = i("federal_estimates_paid")
    cur_pct, cpa = rates.rate(y, "est_current_pct")
    required = total * cur_pct
    prior_tax = inputs.get("prior_year_total_tax")
    rule = "90% of current-year tax"
    if prior_tax is not None:
        high, _ = rates.amount(y, "est_high_agi_threshold", fs)
        key = "est_prior_pct_high" if i("prior_year_agi") > high else "est_prior_pct"
        prior_pct, _ = rates.rate(y, key)
        if prior_tax * prior_pct < required:
            required = prior_tax * prior_pct
            rule = f"{prior_pct * 100:.0f}% of prior-year tax"
    else:
        flags.append("Prior-year tax not entered: safe harbor uses 90% of current-year tax only.")
    min_bal, mba = rates.amount(y, "est_minimum_balance")
    required = cents(max(required, ZERO))
    needs = total - withholding >= min_bal
    t.add(
        "estimate_required",
        "Required annual estimated payment (safe harbor)",
        required if needs else ZERO,
        f"Lesser of 90% of current tax or 100%/110% of prior-year tax ({rule}); none when tax "
        "after withholding is under the minimum",
        f"Sec. 6654(d)(1)(B), (e)(1); {cpa}; {mba}",
        current_tax=total,
        prior_year_tax=prior_tax if prior_tax is not None else "not entered",
        withholding=withholding,
    )
    estimates: list[dict[str, str]] = []
    if needs:
        due = [date(y, 4, 15), date(y, 6, 15), date(y, 9, 15), date(y + 1, 1, 15)]
        quarter = cents(required / 4)
        cumulative = ZERO
        for n, d in enumerate(due, start=1):
            amt_q = cents(required - quarter * 3) if n == 4 else quarter
            cumulative += amt_q
            estimates.append(
                {
                    "quarter": str(n),
                    "due_date": business_day(d).isoformat(),
                    "required": str(amt_q),
                    "cumulative_required": str(cents(cumulative)),
                }
            )
        flags.append(
            "Quarterly schedule treats withholding as paid evenly (Sec. 6654(g)); the "
            "annualized income installment method is not modeled."
        )
    remaining = cents(max(required - withholding - paid, ZERO)) if needs else ZERO
    balance_due = cents(total - withholding - paid)

    # Retirement room.
    deferral_room = cents(max(total_def_limit - allowed_def, ZERO)) if w2 > 0 else ZERO
    se_room = cents(max(se_ret_cap - se_ret, ZERO))

    state_total = state_res.total_tax if state_res else ZERO
    lines = {
        "w2_wages": w2,
        "wages": wages,
        "k1_income": cents(nonpassive_business + passive),
        "guaranteed_payments": cents(gp_total),
        "interest": interest,
        "ordinary_dividends": ord_div,
        "qualified_dividends": q_div,
        "capital_gain": cents(cap_included),
        "passive_income": cents(passive_included),
        "total_income": total_income,
        "se_tax_deduction": se_ded,
        "se_health": se_health,
        "hsa": hsa,
        "se_retirement": se_ret,
        "agi": agi,
        "itemizing": Decimal(1 if itemizing else 0),
        "deduction": deduction,
        "standard_deduction": std,
        "itemized": itemized,
        "salt": salt,
        "qbi_deduction": qres.deduction,
        "qbi_carryforward": qres.carryforward,
        "taxable_income": taxable,
        "income_tax": regular,
        "amt": amt,
        "ctc": ctc_used,
        "actc": actc,
        "rd_credit": rd_used,
        "se_tax": se_tax,
        "additional_medicare": addl_medicare,
        "niit": niit,
        "total_federal_tax": total,
        "federal_withholding": withholding,
        "federal_estimates_paid": paid,
        "estimate_required": required if needs else ZERO,
        "estimate_remaining": remaining,
        "federal_balance_due": balance_due,
        "deferral_room": deferral_room,
        "se_retirement_room": se_room,
        "state_tax": state_total,
        "total_tax": cents(total + state_total),
    }
    if state_res:
        flags.extend(state_res.flags)
    return Form1040Result(
        taxpayer_id=inp.taxpayer_id,
        lines=lines,
        state=state_res,
        estimates=estimates,
        trace=t.lines + (state_res.trace if state_res else []),
        flags=flags,
        checks=checks,
        qbi_components=qres.components,
    )
