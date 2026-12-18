"""Multi-year projector: the plan year and the following years (five in all by default), with
an optional exit (sale of one entity) at the end of one year.

Each year reruns the whole plan (``compute_plan``) on grown books. Revenue grows at the
revenue rate; cost of goods sold and expenses at the expense rate; book depreciation and
separately stated investment items are held flat; W-2 wages grow at the wage rate. The fixed
asset register is depreciated for each year, so planned purchases with a future placed-in-
service date land in their year. Owner basis and suspended losses roll forward from one
year's ending to the next year's beginning. One-time and carryforward inputs (capital gains,
NOL and interest carryforwards, the depreciation planning inputs) apply to the plan year only.

Later years without rate rows of their own use the latest table, optionally indexed
(``project_rates``). The exit is assumed to close on the last day of the exit year; the sold
entity has no activity afterwards.

Exit (one entity, 100% of its owners):
- Asset sale: the register is disposed of at the allocated values (Sec. 1245 recapture
  ordinary, the rest Sec. 1231), the price over the allocated asset values and the basis of
  other assets sold is Sec. 1231 gain on goodwill (Sec. 197, self-created). A pass-through
  then distributes the net proceeds in liquidation (Sec. 331, 731). A C corporation pays
  corporate tax on the gain and its shareholders are taxed on the liquidating distribution
  less stock basis (Sec. 331, 336).
- Stock or interest sale: each owner's share of the net price less ending basis is capital
  gain (Sec. 1001, 1221); for a partnership the share of Sec. 1245 recapture is ordinary
  (Sec. 751(a)). A C corporation's QSBS exclusion (Sec. 1202) applies only when the user
  confirms the facts.
Gain on an active business a material participant sells is excluded from NIIT (Sec.
1411(c)(4)), simplified.
"""

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ez_engine.basis import BasisResult
from ez_engine.book_to_tax import PLLine
from ez_engine.depreciation import compute_depreciation
from ez_engine.money import ZERO, cents
from ez_engine.plan import PlanEntity, PlanInput, PlanResult, PlanTaxpayer, compute_plan
from ez_engine.rates import RateTable, project_rates

HUNDRED = Decimal(100)
ONE = Decimal(1)
TAXPAYER_ONE_TIME = (
    "st_capital_gain",
    "lt_capital_gain",
    "niit_excluded_gain",
    "iso_bargain_element",
    "prior_passive_loss",
    "qbi_loss_carryforward",
    "federal_estimates_paid",
    "state_estimates_paid",
)
ENTITY_ONE_TIME = (
    "qualified_property_additions",
    "sec179_elected",
    "book_depreciation_on_additions",
    "sec174a_transition",
    "interest_carryforward",
    "nol_carryforward",
)
OWNER_ONE_TIME = (
    "capital_contributions",
    "shareholder_loans_made",
    "shareholder_loan_repayments",
    "liabilities_share_change",
)
FLAT_CODES = ("EXP_DEPRECIATION",)


@dataclass(frozen=True)
class Growth:
    revenue: Decimal = ZERO  # 0.05 = 5% over the prior year
    expense: Decimal = ZERO
    wages: Decimal = ZERO


@dataclass(frozen=True)
class ExitInput:
    year: int
    entity_id: str
    kind: str  # asset or stock
    price: Decimal
    selling_costs: Decimal = ZERO
    equipment_value: Decimal | None = None  # register personal property and intangibles
    real_property_value: Decimal | None = None  # register buildings and land
    other_asset_basis: Decimal = ZERO  # tax basis of other assets sold
    apply_qsbs: bool = False


@dataclass(frozen=True)
class MultiYearInput:
    base: PlanInput
    years: int = 5
    growth: tuple[Growth, ...] = ()  # one per year after the plan year
    entity_growth: dict[str, tuple[Growth, ...]] = field(default_factory=dict)
    rate_index: Decimal = ZERO
    exit: ExitInput | None = None


@dataclass
class ExitOwner:
    taxpayer_id: str
    name: str
    pct: Decimal
    proceeds: Decimal = ZERO
    basis: Decimal = ZERO
    ordinary_gain: Decimal = ZERO
    capital_gain: Decimal = ZERO
    qsbs_excluded: Decimal = ZERO
    niit_excluded: Decimal = ZERO
    tax_on_exit: Decimal = ZERO
    after_tax: Decimal = ZERO

    def as_dict(self) -> dict[str, object]:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in self.__dict__.items()}


@dataclass
class ExitResult:
    year: int
    entity_id: str
    entity_name: str
    return_form: str
    kind: str
    price: Decimal
    selling_costs: Decimal
    recapture_1245: Decimal = ZERO
    sec1231_gain: Decimal = ZERO
    goodwill_gain: Decimal = ZERO
    unrecaptured_1250: Decimal = ZERO
    corporate_tax: Decimal = ZERO
    owners: list[ExitOwner] = field(default_factory=list)
    outside_pct: Decimal = ZERO
    tax_on_exit: Decimal = ZERO
    lines: list[dict[str, str]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        d: dict[str, object] = {
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in self.__dict__.items()
            if k not in ("owners", "lines", "flags")
        }
        d["owners"] = [o.as_dict() for o in self.owners]
        d["lines"] = self.lines
        d["flags"] = self.flags
        return d


@dataclass
class YearResult:
    tax_year: int
    plan: PlanResult
    exit: ExitResult | None = None

    def summary(self) -> dict[str, object]:
        p = self.plan
        return {
            "tax_year": self.tax_year,
            "individual_federal_tax": str(p.individual_federal),
            "individual_state_tax": str(p.individual_state),
            "corporate_federal_tax": str(p.corporate_federal),
            "entity_state_tax": str(p.entity_state),
            "total_tax": str(p.total),
            "entities": [
                {
                    "entity_id": e.entity_id,
                    "name": e.entity_name,
                    "return_form": e.return_form,
                    "book_income": str(e.book_income),
                    "ordinary_business_income": str(e.ordinary_business_income),
                    "federal_tax": str(e.federal_tax),
                    "state_tax": str(e.state_tax),
                    "depreciation": str(p.depreciation[e.entity_id].total)
                    if e.entity_id in p.depreciation
                    else None,
                }
                for e in p.entities
            ],
            "taxpayers": [
                {
                    "taxpayer_id": t.taxpayer_id,
                    "agi": str(t.lines.get("agi", ZERO)),
                    "total_federal_tax": str(t.total_federal_tax),
                    "state_tax": str(t.lines.get("state_tax", ZERO)),
                    "total_tax": str(t.total_tax),
                }
                for t in p.taxpayers
            ],
            "basis": [
                {
                    "taxpayer_id": b.taxpayer_id,
                    "entity_id": b.entity_id,
                    "entity_name": b.entity_name,
                    "ending_stock": str(b.ending_stock),
                    "ending_debt": str(b.ending_debt),
                    "loss_suspended": str(b.loss_suspended),
                    "distribution_gain": str(b.distribution_gain),
                }
                for b in p.basis
            ],
            "flags": sorted(
                {f for e in p.entities for f in e.flags} | {f for t in p.taxpayers for f in t.flags}
            ),
        }


@dataclass
class MultiYearResult:
    years: list[YearResult]
    baseline: list[YearResult]  # same years without the exit (equal when there is no exit)
    notes: list[str]

    def as_dict(self) -> dict[str, object]:
        def total(rs: list[YearResult]) -> Decimal:
            return cents(sum((r.plan.total for r in rs), ZERO))

        ex = next((r.exit for r in self.years if r.exit), None)
        return {
            "years": [r.summary() for r in self.years],
            "baseline": [r.summary() for r in self.baseline],
            "total_tax": str(total(self.years)),
            "baseline_total_tax": str(total(self.baseline)),
            "exit": ex.as_dict() if ex else None,
            "notes": self.notes,
        }


def _factor(g: tuple[Growth, ...], k: int, attr: str) -> Decimal:
    f = ONE
    for i in range(min(k, len(g))):
        f *= ONE + getattr(g[i], attr)
    return f


def _grow_lines(lines: tuple[PLLine, ...], rev: Decimal, exp: Decimal) -> tuple[PLLine, ...]:
    out = []
    for ln in lines:
        if ln.category_code in FLAT_CODES or ln.pl_section == "other_income":
            f = ONE
        elif ln.pl_section == "income":
            f = rev
        else:
            f = exp
        out.append(replace(ln, fy_projection=cents(ln.fy_projection * f)))
    return tuple(out)


def _year_input(
    mi: MultiYearInput,
    k: int,
    prev: PlanResult | None,
    sold: set[str],
) -> PlanInput:
    base = mi.base
    y = base.tax_year + k
    ents: list[PlanEntity] = []
    for e in base.entities:
        g = mi.entity_growth.get(e.id) or mi.growth
        if e.id in sold:
            ents.append(replace(e, lines=(), assets=(), inputs={}))
            continue
        inputs = dict(e.inputs)
        if k:
            for key in ENTITY_ONE_TIME:
                inputs.pop(key, None)
        ents.append(
            replace(
                e,
                lines=_grow_lines(e.lines, _factor(g, k, "revenue"), _factor(g, k, "expense"))
                if k
                else e.lines,
                inputs=inputs,
            )
        )
    basis_prev: dict[tuple[str, str], BasisResult] = {}
    tp_prev = {}
    if prev is not None:
        basis_prev = {(b.taxpayer_id, b.entity_id): b for b in prev.basis}
        tp_prev = {t.taxpayer_id: t for t in prev.taxpayers}
    tps: list[PlanTaxpayer] = []
    for t in base.taxpayers:
        inputs = dict(t.inputs)
        owner = {eid: dict(v) for eid, v in t.owner_inputs.items()}
        if k:
            for key in TAXPAYER_ONE_TIME:
                inputs.pop(key, None)
            p = tp_prev.get(t.id)
            if p is not None:
                inputs["prior_year_total_tax"] = p.total_tax
                inputs["prior_year_agi"] = p.lines.get("agi", ZERO)
            for eid, oi in owner.items():
                for key in OWNER_ONE_TIME:
                    oi.pop(key, None)
                if "qsbs_years_held" in oi:
                    oi["qsbs_years_held"] = oi["qsbs_years_held"] + k
                b = basis_prev.get((t.id, eid))
                if b is not None and b.return_form != "1120":
                    oi["beginning_basis"] = b.ending_stock
                    oi["beginning_debt_basis"] = b.ending_debt
                    oi["prior_suspended_loss"] = b.loss_suspended
                elif b is not None:
                    oi["beginning_basis"] = b.ending_stock
                else:
                    oi.pop("prior_suspended_loss", None)
                if eid in sold:
                    oi.clear()
        tps.append(
            replace(
                t,
                w2_wages=cents(t.w2_wages * _factor(mi.growth, k, "wages")),
                inputs=inputs,
                owner_inputs=owner,
            )
        )
    return replace(base, tax_year=y, entities=tuple(ents), taxpayers=tuple(tps))


def _add(m: dict[str, Decimal], key: str, v: Decimal) -> None:
    m[key] = m.get(key, ZERO) + v


def _apply_exit(
    pi: PlanInput, ex: ExitInput, rates: RateTable, before: PlanResult
) -> tuple[PlanResult, ExitResult]:
    ent = next(e for e in pi.entities if e.id == ex.entity_id)
    names = {t.id: t.name for t in pi.taxpayers}
    owners = [o for o in pi.ownership if o.owned_id == ent.id]
    form = ent.return_form
    res = ExitResult(
        year=pi.tax_year,
        entity_id=ent.id,
        entity_name=ent.name,
        return_form=form,
        kind=ex.kind,
        price=ex.price,
        selling_costs=ex.selling_costs,
    )
    if form == "Schedule C" and ex.kind != "asset":
        ex = replace(ex, kind="asset")
        res.kind = "asset"
        res.flags.append("A sole proprietorship is sold as its assets; modeled as an asset sale.")
    if form == "Disregarded":
        res.flags.append(
            f"{ent.name} is disregarded: a sale is a sale of its assets by its owner (Rev. "
            "Rul. 99-6; Reg. 301.7701-2). Modeled as an asset sale."
        )
        ex = replace(ex, kind="asset")
        res.kind = "asset"
    net_price = ex.price - ex.selling_costs
    end = date(pi.tax_year, 12, 31)
    # Register values on the sale date (the disposal-year convention applies).
    selling = [
        replace(a, disposed_on=end, sale_price=ZERO)
        for a in ent.assets
        if a.placed_in_service.year <= pi.tax_year
        and not (a.disposed_on and a.disposed_on.year <= pi.tax_year)
    ]
    selling_ids = {a.id for a in selling}
    dep = compute_depreciation(selling, pi.asset_classes, pi.tax_year, rates)
    at_sale = {r.asset_id: r.amount_realized - r.gain for r in dep.rows}
    pers = [r for r in dep.rows if r.property_type in ("personal", "intangible")]
    real = [r for r in dep.rows if r.property_type in ("real", "land")]
    pers_basis = sum((at_sale[r.asset_id] for r in pers), ZERO)
    real_basis = sum((at_sale[r.asset_id] for r in real), ZERO)
    equip_val = pers_basis if ex.equipment_value is None else ex.equipment_value
    real_val = real_basis if ex.real_property_value is None else ex.real_property_value
    pers_accum = sum((r.accumulated for r in pers), ZERO)
    recapture_potential = cents(min(max(equip_val - pers_basis, ZERO), pers_accum))
    if ex.equipment_value is None and pers:
        res.flags.append(
            "Equipment is valued at its tax basis, so no Sec. 1245 recapture is computed. "
            "Enter the equipment value to measure recapture."
        )
    goodwill = cents(net_price - equip_val - real_val - ex.other_asset_basis)
    res.lines.append({"label": "Net price (price - selling costs)", "value": str(net_price)})
    res.lines.append({"label": "Equipment and intangibles: value", "value": str(equip_val)})
    res.lines.append({"label": "Equipment and intangibles: tax basis", "value": str(pers_basis)})
    res.lines.append({"label": "Real property and land: value", "value": str(real_val)})
    res.lines.append({"label": "Real property and land: tax basis", "value": str(real_basis)})
    res.lines.append({"label": "Other assets sold: tax basis", "value": str(ex.other_asset_basis)})

    def basis_of(tid: str) -> tuple[Decimal, bool]:
        b = next((x for x in before.basis if x.taxpayer_id == tid and x.entity_id == ent.id), None)
        if b is None:
            tp = next((t for t in pi.taxpayers if t.id == tid), None)
            oi = tp.owner_inputs.get(ent.id, {}) if tp else {}
            if "beginning_basis" not in oi:
                return ZERO, False
            return oi["beginning_basis"] + oi.get("capital_contributions", ZERO), True
        return b.ending_stock + b.ending_debt, True

    pass_through = form in ("1120-S", "1065", "Schedule C", "Disregarded")
    tp_add: dict[str, dict[str, Decimal]] = {}
    for o in owners:
        if o.owner_kind == "outside":
            res.outside_pct += o.profit_pct
        elif o.owner_kind == "entity":
            res.flags.append(
                "An entity owner's share of the exit is not modeled; only people's shares are."
            )
    people = [o for o in owners if o.owner_kind == "taxpayer"]

    if ex.kind == "asset":
        sale_assets = []
        for a in ent.assets:
            if a.id not in selling_ids:
                sale_assets.append(a)
                continue
            row = next(r for r in dep.rows if r.asset_id == a.id)
            if row.property_type in ("personal", "intangible"):
                pool, val, n = pers_basis, equip_val, len(pers)
            else:
                pool, val, n = real_basis, real_val, len(real)
            share = (at_sale[a.id] / pool) if pool else ONE / max(n, 1)
            sale_assets.append(replace(a, disposed_on=end, sale_price=cents(val * share)))
        sold_dep = compute_depreciation(sale_assets, pi.asset_classes, pi.tax_year, rates)
        res.recapture_1245 = sum((r.recapture_1245 for r in sold_dep.rows if r.disposed), ZERO)
        res.sec1231_gain = sum((r.sec1231 for r in sold_dep.rows if r.disposed), ZERO)
        res.unrecaptured_1250 = sold_dep.unrecaptured_1250
        res.goodwill_gain = goodwill
        res.flags.extend(sold_dep.flags)
        new_inputs = dict(ent.inputs)
        _add(new_inputs, "register_1231_gain", goodwill)
        ents = tuple(
            replace(e, assets=tuple(sale_assets), inputs=new_inputs) if e.id == ent.id else e
            for e in pi.entities
        )
        res.lines.append(
            {"label": "Sec. 1245 recapture (ordinary)", "value": str(res.recapture_1245)}
        )
        res.lines.append(
            {"label": "Sec. 1231 gain on register assets", "value": str(res.sec1231_gain)}
        )
        res.lines.append(
            {"label": "Goodwill and other intangibles (Sec. 1231)", "value": str(goodwill)}
        )
        if goodwill < 0:
            res.flags.append("The price is below the value of the assets sold; goodwill is a loss.")
        pi_b = replace(pi, entities=ents)
        mid = compute_plan(pi_b, rates, marginal=False)
        corp_tax = ZERO
        if form == "1120":
            e0 = next(e for e in before.entities if e.entity_id == ent.id)
            e1 = next(e for e in mid.entities if e.entity_id == ent.id)
            corp_tax = cents(e1.federal_tax + e1.state_tax - e0.federal_tax - e0.state_tax)
            res.corporate_tax = corp_tax
            res.lines.append({"label": "Corporate tax on the sale", "value": str(corp_tax)})
        proceeds_pool = net_price - corp_tax
        for o in people:
            pct = o.profit_pct / HUNDRED
            ow = ExitOwner(o.owner_id, names.get(o.owner_id, ""), o.profit_pct)
            ow.proceeds = cents(proceeds_pool * pct)
            if form == "1120":
                basis, known = basis_of(o.owner_id)
            else:
                b = next(
                    (x for x in mid.basis if x.taxpayer_id == o.owner_id and x.entity_id == ent.id),
                    None,
                )
                known = b is not None
                basis = (b.ending_stock + b.ending_debt) if b else ZERO
            if not known:
                res.flags.append(
                    f"{ow.name}: beginning basis is not entered, so the liquidation gain uses "
                    "zero basis."
                )
            ow.basis = basis
            if form == "Schedule C" or form == "Disregarded":
                liquidation = ZERO  # the owner sold the assets directly
            else:
                liquidation = cents(ow.proceeds - basis)
            ow.capital_gain = liquidation
            ow.ordinary_gain = cents(res.recapture_1245 * pct)
            k1_gain = cents((res.sec1231_gain + goodwill) * pct) if pass_through else ZERO
            if o.material_participation and pass_through:
                ow.niit_excluded = max(cents(k1_gain + liquidation), ZERO)
            m = tp_add.setdefault(o.owner_id, {})
            _add(m, "lt_capital_gain", liquidation)
            _add(m, "niit_excluded_gain", ow.niit_excluded)
            res.owners.append(ow)
        base_for_people = pi_b
        if form == "1120":
            res.flags.append(
                "C corporation asset sale: corporate tax on the gain, then the net proceeds are "
                "distributed in complete liquidation (Sec. 331, 336). Other corporate assets and "
                "liabilities are not modeled."
            )
        else:
            res.flags.append(
                "Pass-through asset sale: gain flows on the K-1s and raises basis; the net "
                "proceeds are distributed in liquidation (Sec. 331 or 731). Working capital and "
                "liabilities are not modeled."
            )
    else:
        base_for_people = pi
        for o in people:
            pct = o.profit_pct / HUNDRED
            ow = ExitOwner(o.owner_id, names.get(o.owner_id, ""), o.profit_pct)
            ow.proceeds = cents(net_price * pct)
            basis, known = basis_of(o.owner_id)
            if not known:
                res.flags.append(
                    f"{ow.name}: beginning basis is not entered, so gain equals the proceeds."
                )
            ow.basis = basis
            gain = cents(ow.proceeds - basis)
            if form == "1065":
                ow.ordinary_gain = cents(recapture_potential * pct)
                gain = cents(gain - ow.ordinary_gain)
            ow.capital_gain = gain
            if form == "1120" and ex.apply_qsbs:
                tp = next(t for t in pi.taxpayers if t.id == o.owner_id)
                years_held = tp.owner_inputs.get(ent.id, {}).get("qsbs_years_held", ZERO)
                tiers = rates.brackets(pi.tax_year, "qsbs_exclusion_pct", "")
                pct_ex = ZERO
                for tr in tiers:
                    if years_held >= tr.floor:
                        pct_ex = tr.rate
                cap, _ = rates.amount(pi.tax_year, "qsbs_exclusion_cap")
                ow.qsbs_excluded = cents(min(max(gain, ZERO) * pct_ex, cap))
                ow.capital_gain = cents(gain - ow.qsbs_excluded)
            if o.material_participation and form != "1120":
                ow.niit_excluded = max(ow.capital_gain, ZERO)
            m = tp_add.setdefault(o.owner_id, {})
            _add(m, "lt_capital_gain", ow.capital_gain)
            _add(m, "other_income", ow.ordinary_gain)
            _add(m, "niit_excluded_gain", ow.niit_excluded)
            res.owners.append(ow)
        if form == "1065":
            res.flags.append(
                "Partnership interest sale: the share of Sec. 1245 recapture is ordinary under "
                "Sec. 751(a); other hot assets (receivables, inventory) are not modeled."
            )
        if form == "1120":
            if ex.apply_qsbs:
                res.flags.append(
                    "QSBS exclusion applied as directed (Sec. 1202). It depends on facts to "
                    "confirm: original issue, the gross assets test, the active business "
                    "requirement and the holding period (Sec. 1202(c), (d), (e)). A Partner "
                    "must review before this is shown to a client."
                )
            else:
                res.flags.append("QSBS exclusion (Sec. 1202) is not applied.")
        if form == "1120-S":
            res.flags.append(
                "S corporation stock sale: capital gain; a Sec. 338(h)(10) or 336(e) election "
                "would change this to an asset sale and is not modeled."
            )
    if any(o.niit_excluded for o in res.owners):
        res.flags.append(
            "Gain of material participants is excluded from NIIT (Sec. 1411(c)(4)); the "
            "deemed asset sale computation of Reg. 1.1411-7 is simplified."
        )
    tps = []
    for t in base_for_people.taxpayers:
        add = tp_add.get(t.id)
        if not add:
            tps.append(t)
            continue
        inputs = dict(t.inputs)
        for k, v in add.items():
            _add(inputs, k, v)
        tps.append(replace(t, inputs=inputs))
    after = compute_plan(replace(base_for_people, taxpayers=tuple(tps)), rates, marginal=False)
    by_before = {t.taxpayer_id: t.total_tax for t in before.taxpayers}
    for ow in res.owners:
        t1 = next(t for t in after.taxpayers if t.taxpayer_id == ow.taxpayer_id)
        ow.tax_on_exit = cents(t1.total_tax - by_before.get(ow.taxpayer_id, ZERO))
        ow.after_tax = cents(ow.proceeds - ow.tax_on_exit)
    res.tax_on_exit = cents(after.total - before.total)
    res.flags.append(
        "The sale is assumed to close on the last day of the exit year with a single lump-sum "
        "payment; installment sales (Sec. 453), earnouts and state sourcing of gain are not "
        "modeled."
    )
    res.flags = list(dict.fromkeys(res.flags))
    return after, res


def compute_multiyear(mi: MultiYearInput, rates: RateTable) -> MultiYearResult:
    years = [mi.base.tax_year + k for k in range(mi.years)]
    rt, notes = project_rates(rates, years, mi.rate_index)
    notes = list(notes)
    if mi.exit and mi.exit.year not in years:
        raise ValueError(f"exit year {mi.exit.year} is outside {years[0]}-{years[-1]}")
    if mi.exit and mi.exit.entity_id not in {e.id for e in mi.base.entities}:
        raise ValueError("exit entity is not in this client")

    def run(with_exit: bool) -> list[YearResult]:
        out: list[YearResult] = []
        prev: PlanResult | None = None
        sold: set[str] = set()
        for k, y in enumerate(years):
            pi = _year_input(mi, k, prev, sold)
            pr = compute_plan(pi, rt, marginal=False)
            yr = YearResult(y, pr)
            if with_exit and mi.exit and mi.exit.year == y:
                pr2, ex = _apply_exit(pi, mi.exit, rt, pr)
                yr = YearResult(y, pr2, ex)
                sold.add(mi.exit.entity_id)
                prev = pr2
            else:
                prev = pr
            out.append(yr)
        return out

    baseline = run(False)
    scenario = run(True) if mi.exit else baseline
    notes.append(
        "Later years hold investment income, deductions and distributions at plan-year "
        "amounts; contributions, loans, capital gains and carryforward inputs apply to the plan "
        "year only. C corporation NOL and interest carryforwards are not rolled between years."
    )
    return MultiYearResult(scenario, baseline, notes)
