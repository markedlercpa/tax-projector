"""Entity returns for multi-entity structures: Form 1120-S, Form 1065, Form 1120 and
Schedule C. One function, ``compute_entity``, takes the entity's projected P&L, its planning
inputs and the K-1s it receives from lower-tier entities, and returns its tax, its trace and
one ``Flow`` (the K-1, or dividends for a C corporation) per owner.

Entity-level items: Schedule M-1 meals and entertainment; separately stated interest,
dividends, capital gains, rental income and charitable contributions; bonus depreciation and
Sec. 179; the Sec. 174A transition deduction; the Sec. 163(j) interest limit; state entity
taxes (MD and VA pass-through entity tax, DC unincorporated business and franchise tax,
state corporate tax); the R&D credit (Sec. 41 alternative simplified credit); C corporation
NOL (Sec. 172) and charitable (Sec. 170(b)(2)) limits; QBI items (Sec. 199A); and checks for
S corporation eligibility and officer pay.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from ez_engine.book_to_tax import PLLine, book_to_tax
from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine, Tracer

HUNDRED = Decimal("100")
PASS_THROUGH = ("1120-S", "1065", "Schedule C")
FORM_PREFIX = {"1120-S": "1120s", "1065": "1065", "1120": "1120", "Schedule C": "schc"}
FORM_LABEL = {
    "1120-S": "Form 1120-S",
    "1065": "Form 1065",
    "1120": "Form 1120",
    "Schedule C": "Schedule C",
}
SEP_RULES = ("sep_interest", "sep_dividends", "sep_capital_gain", "sep_rental", "sep_charitable")


@dataclass(frozen=True)
class OwnerEdge:
    owner_id: str
    owner_name: str
    owner_kind: str  # taxpayer, entity, or outside (an owner not modeled in this plan)
    profit_pct: Decimal  # 100 = 100%
    material_participation: bool = True
    limited_partner: bool = False
    owner_type: str = ""  # outside owners: corporation, individual, partnership, trust, ...


OUTSIDE_TYPES = (
    "corporation",
    "individual",
    "partnership",
    "trust",
    "tax_exempt",
    "foreign",
    "other",
)


def _individual_owner(o: OwnerEdge) -> bool:
    """Owners whose share a state PTET covers: plan people and outside individuals or trusts."""
    return o.owner_kind == "taxpayer" or (
        o.owner_kind == "outside" and o.owner_type in ("individual", "trust")
    )


def s_corp_outside_owner_issue(owner_type: str) -> str:
    """Why an outside owner of this type may not hold S corporation stock ('' when eligible)."""
    if owner_type in ("corporation", "partnership"):
        return (
            "a corporation or partnership is not an eligible S shareholder, so the S election "
            "terminates (Sec. 1361(b)(1)(B); Sec. 1362(d)(2)). Treat the company as a "
            "partnership or C corporation, or confirm the facts."
        )
    if owner_type == "foreign":
        return (
            "a nonresident alien is not an eligible S shareholder, so the S election terminates "
            "(Sec. 1361(b)(1)(C); Sec. 1362(d)(2))."
        )
    if owner_type in ("trust", "tax_exempt", "other"):
        return (
            "confirm it is an eligible S shareholder: a grantor, QSST or ESBT trust "
            "(Sec. 1361(c)(2), (d), (e)) or a Sec. 401(a) plan or 501(c)(3) organization "
            "(Sec. 1361(c)(6))."
        )
    return ""


@dataclass(frozen=True)
class QbiItem:
    business_id: str
    business_name: str
    qbi: Decimal
    w2_wages: Decimal
    ubia: Decimal
    sstb: bool
    active: bool  # owner materially participates (Sec. 199A(i) minimum deduction)

    def scaled(self, pct: Decimal, active: bool) -> "QbiItem":
        s = pct / HUNDRED
        return QbiItem(
            self.business_id,
            self.business_name,
            cents(self.qbi * s),
            cents(self.w2_wages * s),
            cents(self.ubia * s),
            self.sstb,
            self.active and active,
        )


@dataclass(frozen=True)
class Flow:
    """What one owner receives from one entity: the K-1, or a C corporation's dividends."""

    source_id: str
    source_name: str
    source_form: str
    source_state: str
    owner_id: str
    owner_kind: str
    profit_pct: Decimal
    material_participation: bool = True
    limited_partner: bool = False
    ordinary_income: Decimal = ZERO
    guaranteed_payments: Decimal = ZERO
    se_earnings: Decimal = ZERO
    interest: Decimal = ZERO
    ordinary_dividends: Decimal = ZERO
    qualified_dividends: Decimal = ZERO
    st_capital_gain: Decimal = ZERO
    lt_capital_gain: Decimal = ZERO
    rental_income: Decimal = ZERO
    charitable: Decimal = ZERO
    rd_credit: Decimal = ZERO
    ptet: tuple[tuple[str, Decimal], ...] = ()  # (state, owner's share of PTET paid)
    qbi_items: tuple[QbiItem, ...] = ()


@dataclass(frozen=True)
class EntityInput:
    entity_id: str
    entity_name: str
    return_form: str  # 1120-S, 1065, 1120, Schedule C
    tax_year: int
    lines: tuple[PLLine, ...]
    owners: tuple[OwnerEdge, ...]
    state: str = ""
    sstb: bool = False
    ptet_elected: bool = False
    inputs: Mapping[str, Decimal] = field(default_factory=dict)
    inbound: tuple[Flow, ...] = ()


@dataclass(frozen=True)
class EntityResult:
    entity_id: str
    entity_name: str
    return_form: str
    state: str
    book_income: Decimal
    ordinary_business_income: Decimal
    separately_stated: dict[str, Decimal]
    federal_tax: Decimal  # Form 1120 tax after credits; zero for pass-throughs
    state_tax: Decimal  # entity-level state tax (PTET, UBT, franchise, corporate)
    state_tax_kind: str
    qbi_w2_wages: Decimal
    rd_credit: Decimal
    flows: list[Flow]
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)
    meals_nondeductible: Decimal = ZERO
    entertainment_nondeductible: Decimal = ZERO
    guaranteed_payments: Decimal = ZERO

    def as_dict(self) -> dict[str, object]:
        return {
            "entity_id": self.entity_id,
            "name": self.entity_name,
            "return_form": self.return_form,
            "state": self.state,
            "book_income": str(self.book_income),
            "ordinary_business_income": str(self.ordinary_business_income),
            "separately_stated": {k: str(v) for k, v in self.separately_stated.items()},
            "federal_tax": str(self.federal_tax),
            "state_tax": str(self.state_tax),
            "state_tax_kind": self.state_tax_kind,
            "qbi_w2_wages": str(self.qbi_w2_wages),
            "rd_credit": str(self.rd_credit),
            "k1s": [flow_dict(f) for f in self.flows],
            "trace": [t.as_dict() for t in self.trace],
            "flags": list(self.flags),
            "meals_nondeductible": str(self.meals_nondeductible),
            "entertainment_nondeductible": str(self.entertainment_nondeductible),
            "guaranteed_payments": str(self.guaranteed_payments),
        }


def flow_dict(f: Flow) -> dict[str, object]:
    return {
        "owner_id": f.owner_id,
        "owner_kind": f.owner_kind,
        "profit_pct": str(f.profit_pct),
        "ordinary_income": str(f.ordinary_income),
        "guaranteed_payments": str(f.guaranteed_payments),
        "se_earnings": str(f.se_earnings),
        "interest": str(f.interest),
        "ordinary_dividends": str(f.ordinary_dividends),
        "qualified_dividends": str(f.qualified_dividends),
        "st_capital_gain": str(f.st_capital_gain),
        "lt_capital_gain": str(f.lt_capital_gain),
        "rental_income": str(f.rental_income),
        "charitable": str(f.charitable),
        "rd_credit": str(f.rd_credit),
        "ptet": [[s, str(a)] for s, a in f.ptet],
        "qbi": [
            {
                "business": q.business_name,
                "qbi": str(q.qbi),
                "w2_wages": str(q.w2_wages),
                "ubia": str(q.ubia),
                "sstb": q.sstb,
            }
            for q in f.qbi_items
        ],
    }


def _in(inputs: Mapping[str, Decimal], key: str) -> Decimal:
    return inputs.get(key, ZERO)


def _sum_rule(lines: tuple[PLLine, ...], rule: str) -> Decimal:
    return cents(sum((ln.fy_projection for ln in lines if ln.m1_rule == rule), ZERO))


def _sum_code(lines: tuple[PLLine, ...], *codes: str) -> Decimal:
    return cents(sum((ln.fy_projection for ln in lines if ln.category_code in codes), ZERO))


def _sum_flows(flows: tuple[Flow, ...], attr: str) -> Decimal:
    return cents(sum((getattr(f, attr) for f in flows), ZERO))


def ownership_check(owners: tuple[OwnerEdge, ...]) -> str | None:
    if not owners:
        return "No owner on file: K-1 not issued."
    total = sum((o.profit_pct for o in owners), ZERO)
    if total != HUNDRED:
        return f"Ownership totals {total}%, not 100%. K-1 not issued."
    return None


def compute_entity(inp: EntityInput, rates: RateTable) -> EntityResult:
    res = _compute_entity(inp, rates)
    by_key = {ln.key.rsplit(".", 1)[-1]: ln.value for ln in res.trace}
    return replace(
        res,
        meals_nondeductible=by_key.get("m1_meals", ZERO),
        entertainment_nondeductible=by_key.get("m1_entertainment", ZERO),
        guaranteed_payments=sum((f.guaranteed_payments for f in res.flows), ZERO),
    )


def _compute_entity(inp: EntityInput, rates: RateTable) -> EntityResult:
    form = inp.return_form
    if form not in FORM_PREFIX:
        raise ValueError(f"unsupported return form {form}")
    y = inp.tax_year
    t = Tracer(FORM_PREFIX[form])
    flags: list[str] = []
    is_c = form == "1120"
    btt = book_to_tax(t.prefix, FORM_LABEL[form], inp.lines, y, rates)
    t.lines.extend(btt.trace)

    # Separately stated items in the books (income items positive, charitable positive).
    sep = {
        "interest": _sum_rule(inp.lines, "sep_interest"),
        "dividends": _sum_rule(inp.lines, "sep_dividends"),
        "capital_gain": _sum_rule(inp.lines, "sep_capital_gain"),
        "rental": _sum_rule(inp.lines, "sep_rental"),
        "charitable": _sum_rule(inp.lines, "sep_charitable"),
    }
    inbound = inp.inbound
    in_ord = _sum_flows(inbound, "ordinary_income")
    in_gp = _sum_flows(inbound, "guaranteed_payments")
    in_int = _sum_flows(inbound, "interest")
    in_div = _sum_flows(inbound, "ordinary_dividends")
    in_qdiv = _sum_flows(inbound, "qualified_dividends")
    in_st = _sum_flows(inbound, "st_capital_gain")
    in_lt = _sum_flows(inbound, "lt_capital_gain")
    in_rent = _sum_flows(inbound, "rental_income")
    in_char = _sum_flows(inbound, "charitable")
    in_rd = _sum_flows(inbound, "rd_credit")

    if is_c:
        own_ordinary = btt.adjusted
        rule = (
            "Book net income + M-1 nondeductible items (all income is taxable to the corporation)"
        )
    else:
        own_ordinary = cents(
            btt.adjusted
            - sep["interest"]
            - sep["dividends"]
            - sep["capital_gain"]
            - sep["rental"]
            + sep["charitable"]
        )
        rule = (
            "Book net income + M-1 nondeductible items - separately stated income "
            "+ separately stated charitable contributions"
        )
    t.add(
        "ordinary_before_adjustments",
        "Ordinary income before depreciation and interest adjustments",
        own_ordinary,
        rule,
        "Sec. 702(a); Sec. 1366(a)(1); Sec. 63(a)" if not is_c else "Sec. 63(a)",
        book_income=btt.book_income,
        meals=btt.meals_nondeductible,
        entertainment=btt.entertainment_nondeductible,
        **({} if is_c else {f"sep_{k}": v for k, v in sep.items()}),
    )

    # Dispositions from the fixed asset register: Sec. 1245 recapture (and a net Sec. 1231
    # loss) is ordinary; a net Sec. 1231 gain is separately stated as long-term gain.
    reg_ordinary = _in(inp.inputs, "register_ordinary_gain")
    reg_1231 = _in(inp.inputs, "register_1231_gain")
    if reg_ordinary or reg_1231:
        t.add(
            "asset_dispositions",
            "Gain (loss) on sale of business property (Form 4797)",
            reg_ordinary + reg_1231,
            "Ordinary: Sec. 1245 recapture and net Sec. 1231 loss; net Sec. 1231 gain "
            + ("is taxable income" if is_c else "is separately stated"),
            "Sec. 1245(a); Sec. 1231(a); Sec. 1001",
            ordinary=reg_ordinary,
            sec1231=reg_1231,
        )
        own_ordinary = cents(own_ordinary + reg_ordinary + (reg_1231 if is_c else ZERO))
        if not is_c:
            sep["capital_gain"] = cents(sep["capital_gain"] + reg_1231)

    # Depreciation: from the fixed asset register when the entity has one; otherwise
    # Sec. 179 then bonus on the planning inputs, less book depreciation already booked.
    additions = _in(inp.inputs, "qualified_property_additions")
    elected_179 = _in(inp.inputs, "sec179_elected")
    book_dep = _in(inp.inputs, "book_depreciation_on_additions")
    dep_adj = ZERO
    if "register_tax_depreciation" in inp.inputs:
        reg_dep = inp.inputs["register_tax_depreciation"]
        booked = _sum_code(inp.lines, "EXP_DEPRECIATION")
        dep_adj = t.add(
            "depreciation_adjustment",
            "Tax depreciation over book (fixed asset register)",
            reg_dep - booked,
            "Register Sec. 179 + bonus + MACRS + amortization - book depreciation expense",
            "Sec. 167(a); Sec. 168; Sec. 179; Sec. 197",
            register_tax_depreciation=reg_dep,
            book_depreciation=booked,
        )
        if additions or elected_179 or book_dep:
            flags.append(
                "The fixed asset register replaces the depreciation planning inputs "
                "(qualified property, Sec. 179 elected, book depreciation on additions); "
                "those inputs are ignored."
            )
    elif additions or elected_179 or book_dep:
        limit, lim_auth = rates.amount(y, "sec179_limit")
        phase, ph_auth = rates.amount(y, "sec179_phaseout")
        reduced_limit = max(limit - max(additions - phase, ZERO), ZERO)
        s179 = min(elected_179, reduced_limit, additions)
        if elected_179 > s179:
            flags.append(
                f"Sec. 179 elected {elected_179} exceeds the allowable {s179} "
                "(dollar limit, phase-out or cost). The excess is not deducted."
            )
        bonus_pct, bonus_auth = rates.rate(y, "bonus_pct")
        bonus = cents((additions - s179) * bonus_pct)
        tax_dep = cents(s179 + bonus)
        dep_adj = t.add(
            "depreciation_adjustment",
            "Tax depreciation over book (Sec. 179 and bonus)",
            tax_dep - book_dep,
            "Sec. 179 allowed + bonus on remaining cost - book depreciation on those additions",
            f"{lim_auth}; phase-out: {ph_auth}; bonus: {bonus_auth}",
            additions=additions,
            sec179_elected=elected_179,
            sec179_allowed=s179,
            bonus_pct=bonus_pct,
            bonus=bonus,
            book_depreciation=book_dep,
        )
        flags.append(
            "Sec. 179 business income limit (Sec. 179(b)(3)) and state decoupling from bonus "
            "and Sec. 179 are not modeled."
        )
    r_and_e = _in(inp.inputs, "sec174a_transition")
    if r_and_e:
        t.add(
            "sec174a_transition",
            "Sec. 174A: remaining pre-2025 domestic R&E deducted",
            r_and_e,
            "Unamortized domestic research costs deducted under the transition rule",
            "Sec. 174A; P.L. 119-21 transition rules",
            amount=r_and_e,
        )

    other_bt = _in(inp.inputs, "other_book_tax_adjustments")
    if other_bt:
        t.add(
            "other_book_tax_adjustments",
            "Other book-to-tax adjustments (compliance workpaper)",
            other_bt,
            "Sum of the preparer's Schedule M-1 rows that change ordinary income",
            "Sec. 61(a); Sec. 162(a); support and authority on each workpaper row",
            amount=other_bt,
        )
        own_ordinary = cents(own_ordinary + other_bt)
    ordinary_pre_interest = cents(own_ordinary - dep_adj - r_and_e + in_ord + in_gp)
    if is_c:
        ordinary_pre_interest = cents(
            ordinary_pre_interest + in_int + in_div + in_st + in_lt + in_rent
        )
    if inbound:
        t.add(
            "inbound_k1",
            "Income from lower-tier entities",
            in_ord + in_gp + ((in_int + in_div + in_st + in_lt + in_rent) if is_c else ZERO),
            "K-1 ordinary income and guaranteed payments received"
            + (" plus separately stated items and dividends" if is_c else ""),
            "Sec. 702(a); Sec. 1366(a); Sec. 61(a)",
            **{f"from_{f.source_name}": f.ordinary_income for f in inbound},
        )

    # Sec. 163(j) business interest limit.
    interest_exp = _sum_code(inp.lines, "EXP_INTEREST")
    carry = _in(inp.inputs, "interest_carryforward")
    gross_receipts = _in(inp.inputs, "avg_gross_receipts") or _sum_code(
        inp.lines, "INC_GROSS_RECEIPTS"
    )
    interest_disallowed = ZERO
    if interest_exp > 0 or carry > 0:
        small, small_auth = rates.amount(y, "sec448c_gross_receipts")
        if gross_receipts <= small:
            t.add(
                "sec163j",
                "Business interest limit: small business exemption",
                ZERO,
                "Average gross receipts at or below the Sec. 448(c) threshold: no limit",
                f"Sec. 163(j)(3); {small_auth}",
                gross_receipts=gross_receipts,
                threshold=small,
            )
            if not _in(inp.inputs, "avg_gross_receipts"):
                flags.append(
                    "Sec. 163(j) small business test uses projected gross receipts; enter the "
                    "prior 3-year average for the actual test (Sec. 448(c))."
                )
            if carry:
                interest_disallowed = -carry  # carryforward fully deducted
        else:
            pct, pct_auth = rates.rate(y, "sec163j_ati_pct")
            bii = _in(inp.inputs, "business_interest_income")
            depreciation = _sum_code(inp.lines, "EXP_DEPRECIATION") + max(dep_adj, ZERO)
            ati = max(ordinary_pre_interest + interest_exp - bii + depreciation, ZERO)
            limit = cents(bii + ati * pct)
            total_interest = interest_exp + carry
            allowed = min(total_interest, limit)
            interest_disallowed = cents(interest_exp - allowed)  # vs booked expense
            t.add(
                "sec163j",
                "Business interest disallowed (carried forward)",
                max(total_interest - allowed, ZERO),
                "Interest + carryforward - (business interest income + ATI x 30%); ATI adds back "
                "interest and depreciation",
                f"Sec. 163(j)(1), (8); {pct_auth}",
                interest_expense=interest_exp,
                carryforward=carry,
                business_interest_income=bii,
                ati=ati,
                limit=limit,
                allowed=allowed,
            )
            if form == "1065" and total_interest > allowed:
                flags.append(
                    "Excess business interest of a partnership is allocated to partners and "
                    "carried at the partner level (Sec. 163(j)(4)(B)); modeled as an entity-level "
                    "disallowance."
                )
    ordinary_pre_state = cents(ordinary_pre_interest + interest_disallowed)

    # State entity-level tax.
    state_tax, state_kind = ZERO, ""
    individual_pct = sum((o.profit_pct for o in inp.owners if _individual_owner(o)), ZERO) / HUNDRED
    base_for_state = max(
        ordinary_pre_state
        + (
            (sep["interest"] + sep["dividends"] + sep["capital_gain"] + sep["rental"])
            if not is_c
            else ZERO
        ),
        ZERO,
    )
    st = inp.state
    if is_c and st in ("MD", "VA", "DC"):
        r, a = rates.rate(y, "corp_rate", jurisdiction=st)
        state_tax = t.add(
            "state_corporate_tax",
            f"{st} corporate income tax",
            max(ordinary_pre_state, ZERO) * r,
            "Federal taxable income before state tax x state rate (no apportionment or "
            "state modifications)",
            a,
            base=max(ordinary_pre_state, ZERO),
            rate=r,
        )
        state_kind = f"{st} corporate income tax"
    elif form in ("1120-S", "1065") and st in ("MD", "VA") and inp.ptet_elected:
        r, a = rates.rate(y, "ptet_rate", jurisdiction=st)
        base = cents(base_for_state * individual_pct)
        state_tax = t.add(
            "ptet",
            f"{st} pass-through entity tax",
            base * r,
            "Income allocable to individual members x PTET rate",
            f"{a}; federal deduction: Notice 2020-75",
            income=base_for_state,
            individual_share=individual_pct,
            rate=r,
        )
        state_kind = f"{st} pass-through entity tax"
        flags.append(
            f"{st} PTET is computed on all income allocable to individual members at one rate. "
            "Nonresident and tiered-member rules are not modeled."
        )
    elif form == "1120-S" and st == "DC":
        r, a = rates.rate(y, "corp_rate", jurisdiction="DC")
        state_tax = t.add(
            "dc_franchise",
            "DC business franchise tax (S corporation)",
            base_for_state * r,
            "DC taxes S corporations as corporations: income x rate",
            a,
            base=base_for_state,
            rate=r,
        )
        state_kind = "DC franchise tax"
    elif form in ("1065", "Schedule C") and st == "DC" and not _in(inp.inputs, "dc_ubt_exempt"):
        r, a = rates.rate(y, "ubt_rate", jurisdiction="DC")
        ex, ex_auth = rates.amount(y, "ubt_exemption", jurisdiction="DC")
        sal_pct, sal_auth = rates.rate(y, "ubt_salary_allowance_pct", jurisdiction="DC")
        allowance = cents(base_for_state * sal_pct)
        taxable = max(base_for_state - allowance - ex, ZERO)
        state_tax = t.add(
            "dc_ubt",
            "DC unincorporated business franchise tax",
            taxable * r,
            "(Income - owner services allowance - exemption) x rate",
            f"{a}; exemption: {ex_auth}; allowance: {sal_auth}",
            income=base_for_state,
            owner_allowance=allowance,
            exemption=ex,
            rate=r,
        )
        state_kind = "DC unincorporated business tax"
        flags.append(
            "DC UBT owner services allowance is taken at the maximum percentage; confirm "
            "reasonable compensation for owner services."
        )
    if st == "other":
        flags.append("State tax for states other than MD, VA and DC is not modeled.")
    if inp.ptet_elected and not (form in ("1120-S", "1065") and st in ("MD", "VA")):
        flags.append(
            "PTET election is set but applies only to MD or VA S corporations and partnerships."
        )

    obi = t.add(
        "obi" if not is_c else "taxable_income_before_nol",
        "Ordinary business income" if not is_c else "Taxable income before NOL and charitable",
        ordinary_pre_state - state_tax,
        "Ordinary income after depreciation, Sec. 174A, interest limit and state entity tax",
        "Sec. 164(a)(3); Sec. 163(j); Sec. 168(k); Sec. 179",
        before_state_tax=ordinary_pre_state,
        state_tax=state_tax,
    )

    # R&D credit (alternative simplified credit).
    rd = ZERO
    qre = _in(inp.inputs, "qre_current")
    if qre > 0:
        prior = _in(inp.inputs, "qre_prior3_avg")
        if prior > 0:
            rate, ra = rates.rate(y, "rd_asc_rate")
            base_pct, ba = rates.rate(y, "rd_asc_base_pct")
            rd = t.add(
                "rd_credit",
                "Research credit (alternative simplified)",
                max(qre - prior * base_pct, ZERO) * rate,
                "(QRE - 50% of prior 3-year average QRE) x 14%",
                f"Sec. 41(c)(4)(A); {ra}; {ba}",
                qre=qre,
                prior_avg=prior,
            )
        else:
            rate, ra = rates.rate(y, "rd_asc_startup_rate")
            rd = t.add(
                "rd_credit",
                "Research credit (alternative simplified, no prior QRE)",
                qre * rate,
                "QRE x 6% when there are no QRE in any of the prior 3 years",
                f"Sec. 41(c)(4)(B); {ra}",
                qre=qre,
            )
        flags.append(
            "Research credit: the Sec. 280C(c) reduction of the Sec. 174A deduction (or the "
            "reduced credit election) and the payroll tax election (Sec. 41(h)) are not modeled."
        )
    rd_total = cents(rd + in_rd)

    w2 = inp.inputs.get("w2_wages_199a")
    if w2 is None:
        codes = ("EXP_OFFICER_COMP", "EXP_SALARIES") if form == "1120-S" else ("EXP_SALARIES",)
        w2 = _sum_code(inp.lines, *codes)
    ubia = _in(inp.inputs, "ubia")

    blocked = ownership_check(inp.owners)
    if blocked:
        flags.append(blocked)

    if is_c:
        return _finish_c(
            inp,
            rates,
            t,
            flags,
            btt.book_income,
            obi,
            sep,
            in_char,
            rd_total,
            state_tax,
            state_kind,
            blocked,
            in_qdiv,
        )

    # Pass-through checks.
    officer = _sum_code(inp.lines, "EXP_OFFICER_COMP")
    if form == "1120-S":
        if any(o.owner_kind == "entity" for o in inp.owners):
            flags.append(
                "S corporation eligibility: an entity owner generally terminates the S election "
                "(Sec. 1361(b)(1)(B)). Confirm the owner is a qualifying trust, estate or a "
                "disregarded entity of an individual."
            )
        for o in inp.owners:
            note = s_corp_outside_owner_issue(o.owner_type) if o.owner_kind == "outside" else ""
            if note:
                flags.append(f"{o.owner_name}: {note}")
        if obi > 0 and officer <= 0:
            flags.append(
                "No officer compensation is projected while the S corporation has income. "
                "Shareholder-employees must be paid reasonable compensation (Rev. Rul. 74-44; "
                "Watson v. U.S., 668 F.3d 1008 (8th Cir. 2012)). Use the compensation scenario."
            )
    if form == "1065" and len(inp.owners) == 1:
        flags.append("A partnership needs two or more partners; one owner is a disregarded entity.")
    if form == "Schedule C" and (len(inp.owners) != 1 or inp.owners[0].owner_kind != "taxpayer"):
        flags.append("Schedule C needs exactly one individual owner (or married couple).")

    gp_total = _sum_rule(inp.lines, "guaranteed_payment") if form == "1065" else ZERO
    own_qbi = cents(obi - in_ord - in_gp)
    own_item = QbiItem(
        inp.entity_id, inp.entity_name, own_qbi, cents(w2), cents(ubia), inp.sstb, True
    )
    t.add(
        "qbi_item",
        "Qualified business income from this business",
        own_qbi,
        "Ordinary business income excluding lower-tier K-1 income (which carries its own QBI)",
        "Sec. 199A(c)(1), (c)(3); Reg. 1.199A-3(b)",
        w2_wages=w2,
        ubia=ubia,
        sstb=inp.sstb,
    )
    flows: list[Flow] = []
    if not blocked:
        for o in inp.owners:
            s = o.profit_pct / HUNDRED
            ordinary = cents(obi * s)
            gp = cents(gp_total * s)
            not_se = cents(reg_ordinary * s)  # Sec. 1402(a)(3): property gains are not SE
            if form == "1065":
                se = gp if o.limited_partner else cents(ordinary - not_se + gp)
            elif form == "Schedule C":
                se = cents(ordinary - not_se)
            else:
                se = ZERO
            ptet: tuple[tuple[str, Decimal], ...] = ()
            if (
                state_kind.endswith("pass-through entity tax")
                and o.owner_kind == "taxpayer"
                and individual_pct
            ):
                ptet = ((st, cents(state_tax * o.profit_pct / HUNDRED / individual_pct)),)
            inbound_items = tuple(
                q.scaled(o.profit_pct, o.material_participation)
                for f in inbound
                for q in f.qbi_items
            )
            inbound_ptet: dict[str, Decimal] = {}
            for f in inbound:
                for pst, amt in f.ptet:
                    inbound_ptet[pst] = inbound_ptet.get(pst, ZERO) + cents(amt * s)
            flows.append(
                Flow(
                    source_id=inp.entity_id,
                    source_name=inp.entity_name,
                    source_form=form,
                    source_state=st,
                    owner_id=o.owner_id,
                    owner_kind=o.owner_kind,
                    profit_pct=o.profit_pct,
                    material_participation=o.material_participation,
                    limited_partner=o.limited_partner,
                    ordinary_income=ordinary,
                    guaranteed_payments=gp,
                    se_earnings=se,
                    interest=cents((sep["interest"] + in_int) * s),
                    ordinary_dividends=cents((sep["dividends"] + in_div) * s),
                    qualified_dividends=cents((sep["dividends"] + in_qdiv) * s),
                    st_capital_gain=cents(in_st * s),
                    lt_capital_gain=cents((sep["capital_gain"] + in_lt) * s),
                    rental_income=cents((sep["rental"] + in_rent) * s),
                    charitable=cents((sep["charitable"] + in_char) * s),
                    rd_credit=cents(rd_total * s),
                    ptet=ptet + tuple(inbound_ptet.items()),
                    qbi_items=(
                        own_item.scaled(o.profit_pct, o.material_participation),
                        *inbound_items,
                    ),
                )
            )
            t.add(
                f"k1.{o.owner_id}",
                f"K-1 ordinary income: {o.owner_name}",
                ordinary,
                "Ordinary business income x owner share",
                "Sec. 702(a); Sec. 704(a); Sec. 1366(a); Sec. 1377(a)"
                if form != "Schedule C"
                else "Sec. 162; Schedule C line 31",
                obi=obi,
                profit_pct=o.profit_pct,
                guaranteed_payments=gp,
                se_earnings=se,
            )
        if form == "1065" and gp_total:
            flags.append(
                "Guaranteed payments are allocated by profit share; actual payments by partner "
                "are not entered."
            )
        if sep["dividends"]:
            flags.append("Entity dividends are treated as qualified dividends (Sec. 1(h)(11)).")
        if sep["capital_gain"]:
            flags.append("Entity capital gains are treated as long-term.")
    return EntityResult(
        entity_id=inp.entity_id,
        entity_name=inp.entity_name,
        return_form=form,
        state=st,
        book_income=btt.book_income,
        ordinary_business_income=obi,
        separately_stated={k: v for k, v in sep.items() if v},
        federal_tax=ZERO,
        state_tax=state_tax,
        state_tax_kind=state_kind,
        qbi_w2_wages=cents(w2),
        rd_credit=rd_total,
        flows=flows,
        trace=t.lines,
        flags=flags,
    )


def _finish_c(
    inp: EntityInput,
    rates: RateTable,
    t: Tracer,
    flags: list[str],
    book_income: Decimal,
    ti_before: Decimal,
    sep: dict[str, Decimal],
    in_char: Decimal,
    rd: Decimal,
    state_tax: Decimal,
    state_kind: str,
    blocked: str | None,
    in_qdiv: Decimal,
) -> EntityResult:
    y = inp.tax_year
    # Charitable: books already deducted it; add back and allow up to 10% of TI.
    char = cents(sep["charitable"] + in_char)
    ti_pre_char = cents(ti_before + sep["charitable"])
    allowed_char = ZERO
    if char:
        pct, a = rates.rate(y, "corp_charitable_limit_pct")
        allowed_char = t.add(
            "charitable",
            "Charitable contributions allowed",
            min(char, max(ti_pre_char, ZERO) * pct),
            "Lesser of contributions or 10% of taxable income before the deduction; excess "
            "carries forward 5 years",
            f"Sec. 170(b)(2)(A); {a}",
            contributions=char,
            taxable_income_before=ti_pre_char,
        )
    ti_pre_nol = cents(ti_pre_char - allowed_char)
    nol = _in(inp.inputs, "nol_carryforward")
    nol_used = ZERO
    if nol and ti_pre_nol > 0:
        pct, a = rates.rate(y, "nol_limit_pct")
        nol_used = t.add(
            "nol",
            "Net operating loss deduction",
            min(nol, ti_pre_nol * pct),
            "Lesser of carryforward or 80% of taxable income (post-2017 losses)",
            f"Sec. 172(a)(2); {a}",
            carryforward=nol,
            taxable_income=ti_pre_nol,
        )
    if ti_pre_nol < 0:
        flags.append(f"Projected loss of {-ti_pre_nol}: creates a Sec. 172 NOL carryforward.")
    taxable = t.add(
        "taxable_income",
        "Taxable income",
        max(ti_pre_nol - nol_used, ZERO),
        "Taxable income before NOL - NOL deduction",
        "Sec. 63(a); Form 1120 line 30",
        before_nol=ti_pre_nol,
        nol=nol_used,
    )
    if sep["dividends"] or in_qdiv:
        flags.append("Dividends received deduction (Sec. 243) is not modeled.")
    if sep["capital_gain"] < 0:
        flags.append("Corporate net capital loss is not deductible (Sec. 1211(a)); not separated.")
    rate, ra = rates.rate(y, "corp_rate")
    tax = t.add(
        "income_tax",
        "Corporate income tax",
        taxable * rate,
        "Taxable income x corporate rate",
        f"{ra}; Form 1120 Schedule J line 1a",
        taxable_income=taxable,
        rate=rate,
    )
    used_rd = ZERO
    if rd:
        used_rd = t.add(
            "rd_credit_used",
            "Research credit used",
            min(rd, tax),
            "Credit limited to income tax",
            "Sec. 38(c)(1); Sec. 41",
            credit=rd,
            tax=tax,
        )
        flags.append(
            "Research credit is limited to income tax only; the Sec. 38(c) general business "
            "credit limit is not applied. Unused credit carries forward 20 years (Sec. 39)."
        )
    federal = t.add(
        "federal_tax",
        "Federal tax after credits",
        tax - used_rd,
        "Income tax - research credit used",
        "Form 1120 Schedule J",
        income_tax=tax,
        credit=used_rd,
    )
    flags.append(
        "Form 1120 excludes the dividends received deduction (Sec. 243), the corporate AMT "
        "(Sec. 55(b)(2)) and accumulated earnings tax (Sec. 531)."
    )
    flows: list[Flow] = []
    divs = _in(inp.inputs, "dividends_paid")
    if divs and not blocked:
        for o in inp.owners:
            amt = cents(divs * o.profit_pct / HUNDRED)
            flows.append(
                Flow(
                    source_id=inp.entity_id,
                    source_name=inp.entity_name,
                    source_form="1120",
                    source_state=inp.state,
                    owner_id=o.owner_id,
                    owner_kind=o.owner_kind,
                    profit_pct=o.profit_pct,
                    ordinary_dividends=amt,
                    qualified_dividends=amt,
                )
            )
            t.add(
                f"dividend.{o.owner_id}",
                f"Dividends to {o.owner_name}",
                amt,
                "Dividends paid x ownership",
                "Sec. 301(c)(1); Sec. 316; Sec. 1(h)(11)",
                dividends_paid=divs,
                pct=o.profit_pct,
            )
        flags.append("Dividends are assumed paid from earnings and profits and qualified.")
    return EntityResult(
        entity_id=inp.entity_id,
        entity_name=inp.entity_name,
        return_form="1120",
        state=inp.state,
        book_income=book_income,
        ordinary_business_income=taxable,
        separately_stated={k: v for k, v in sep.items() if v},
        federal_tax=federal,
        state_tax=state_tax,
        state_tax_kind=state_kind,
        qbi_w2_wages=ZERO,
        rd_credit=rd,
        flows=flows,
        trace=t.lines,
        flags=flags,
    )


def with_form(inp: EntityInput, form: str) -> EntityInput:
    return replace(inp, return_form=form)
