"""Fixed asset register: MACRS depreciation, Sec. 179, bonus, Sec. 197 amortization and
disposals (Sec. 1245 recapture, Sec. 1231).

Recovery periods, methods and conventions come from the asset class table (seed CSV); limits
and the bonus percentage come from the rate table. MACRS is computed by formula (Sec. 168(b):
declining balance switching to straight line in the year straight line is larger, with the
half-year, mid-quarter or mid-month convention), which is what the optional IRS tables in
Rev. Proc. 87-57 and Pub. 946 Appendix A round to two decimals.

Assumptions (flagged in the output): calendar tax year for conventions; 100% business use;
general depreciation system only (no ADS); the mid-quarter test runs on each entity's
personal property placed in service in the year.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ez_engine.money import ZERO, cents
from ez_engine.rates import RateTable
from ez_engine.trace import TraceLine, Tracer

ONE = Decimal(1)
TWELVE = Decimal(12)
MQ_TEST = Decimal("0.40")  # Sec. 168(d)(3)(A): more than 40% in the last 3 months


@dataclass(frozen=True)
class AssetClass:
    key: str
    label: str
    recovery_years: Decimal
    method: str  # 200DB, 150DB, SL, AMORT, NONE
    convention: str  # HY (mid-quarter tested), MM, AM (monthly), NONE
    property_type: str  # personal, real, intangible, land
    bonus_eligible: bool
    sec179_eligible: bool
    authority: str


@dataclass(frozen=True)
class Asset:
    id: str
    description: str
    class_key: str
    cost: Decimal
    placed_in_service: date
    sec179: Decimal = ZERO  # Sec. 179 elected on this asset (placed-in-service year)
    bonus_pct: Decimal | None = None  # None: rate table for the placed-in-service year
    bonus_elect_out: bool = False
    disposed_on: date | None = None
    sale_price: Decimal = ZERO  # amount realized, net of selling costs


@dataclass(frozen=True)
class AssetYear:
    asset_id: str
    description: str
    class_key: str
    property_type: str
    cost: Decimal
    convention: str
    beginning_basis: Decimal  # adjusted basis at the start of the year
    sec179: Decimal
    bonus: Decimal
    depreciation: Decimal  # MACRS or amortization for the year
    accumulated: Decimal  # all depreciation through year end (179 and bonus included)
    ending_basis: Decimal
    disposed: bool = False
    amount_realized: Decimal = ZERO
    gain: Decimal = ZERO
    recapture_1245: Decimal = ZERO
    sec1231: Decimal = ZERO
    unrecaptured_1250: Decimal = ZERO

    @property
    def total_deduction(self) -> Decimal:
        return self.sec179 + self.bonus + self.depreciation

    def as_dict(self) -> dict[str, object]:
        return {
            "asset_id": self.asset_id,
            "description": self.description,
            "class_key": self.class_key,
            "property_type": self.property_type,
            "cost": str(self.cost),
            "convention": self.convention,
            "beginning_basis": str(self.beginning_basis),
            "sec179": str(self.sec179),
            "bonus": str(self.bonus),
            "depreciation": str(self.depreciation),
            "total_deduction": str(self.total_deduction),
            "accumulated": str(self.accumulated),
            "ending_basis": str(self.ending_basis),
            "disposed": self.disposed,
            "amount_realized": str(self.amount_realized),
            "gain": str(self.gain),
            "recapture_1245": str(self.recapture_1245),
            "sec1231": str(self.sec1231),
            "unrecaptured_1250": str(self.unrecaptured_1250),
        }


@dataclass(frozen=True)
class DepreciationResult:
    tax_year: int
    rows: list[AssetYear]
    sec179: Decimal
    bonus: Decimal
    regular: Decimal
    ordinary_gain: Decimal  # Sec. 1245 recapture plus a net Sec. 1231 loss
    sec1231_gain: Decimal  # net Sec. 1231 gain (long-term capital gain treatment)
    unrecaptured_1250: Decimal
    trace: list[TraceLine]
    flags: list[str] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return self.sec179 + self.bonus + self.regular

    def as_dict(self) -> dict[str, object]:
        return {
            "tax_year": self.tax_year,
            "rows": [r.as_dict() for r in self.rows],
            "sec179": str(self.sec179),
            "bonus": str(self.bonus),
            "regular": str(self.regular),
            "total": str(self.total),
            "ordinary_gain": str(self.ordinary_gain),
            "sec1231_gain": str(self.sec1231_gain),
            "unrecaptured_1250": str(self.unrecaptured_1250),
            "trace": [t.as_dict() for t in self.trace],
            "flags": list(self.flags),
        }


def _quarter(d: date) -> int:
    return (d.month - 1) // 3 + 1


def first_year_fraction(convention: str, pis: date) -> Decimal:
    """Share of a full year's depreciation allowed in the placed-in-service year."""
    if convention == "HY":
        return Decimal("0.5")
    if convention == "MQ":
        return (TWELVE - 3 * _quarter(pis) + Decimal("1.5")) / TWELVE
    if convention == "MM":
        return (TWELVE - pis.month + Decimal("0.5")) / TWELVE
    raise ValueError(f"unknown convention {convention}")


def disposal_fraction(convention: str, disposed: date) -> Decimal:
    """Share of a full year's depreciation allowed in the year of disposition."""
    if convention == "HY":
        return Decimal("0.5")
    if convention == "MQ":
        return (3 * _quarter(disposed) - Decimal("1.5")) / TWELVE
    if convention == "MM":
        return (disposed.month - Decimal("0.5")) / TWELVE
    raise ValueError(f"unknown convention {convention}")


def macrs_schedule(
    basis: Decimal, life: Decimal, method: str, convention: str, pis: date
) -> list[tuple[Decimal, Decimal]]:
    """Yearly (deduction, year fraction) from the placed-in-service year to full recovery.

    Declining balance at factor / life, switching to straight line over the remaining
    recovery period in the first year straight line is larger (Sec. 168(b)(1)); the last year
    takes what is left, so the total equals the basis exactly.
    """
    if basis <= 0 or life <= 0:
        return []
    factor = {"200DB": Decimal(2), "150DB": Decimal("1.5"), "SL": ZERO}[method]
    f1 = first_year_fraction(convention, pis)
    remaining = basis
    left = life
    out: list[tuple[Decimal, Decimal]] = []
    k = 0
    while remaining > 0:
        frac = f1 if k == 0 else min(ONE, left)
        if left <= frac or k > 60:
            dep = remaining
        else:
            sl = remaining * frac / left
            db = remaining * factor / life * frac
            dep = cents(max(sl, db))
        out.append((dep, frac))
        remaining -= dep
        left -= frac
        k += 1
    return out


def amortization_schedule(basis: Decimal, life: Decimal, start: date) -> list[Decimal]:
    """Sec. 197: ratably over 180 months from the month acquired (calendar years)."""
    months = int(life * 12)
    if basis <= 0 or months <= 0:
        return []
    monthly = basis / months
    first = 12 - start.month + 1
    out: list[Decimal] = []
    used = 0
    taken = ZERO
    while used < months:
        n = min(first if not out else 12, months - used)
        used += n
        amt = basis - taken if used >= months else cents(monthly * n)
        out.append(amt)
        taken += amt
    return out


def _bonus_pct(a: Asset, c: AssetClass, rates: RateTable, flags: list[str]) -> Decimal:
    if not c.bonus_eligible or a.bonus_elect_out:
        return ZERO
    if a.bonus_pct is not None:
        return a.bonus_pct
    y = a.placed_in_service.year
    if rates.has(y, "bonus_pct"):
        return rates.rate(y, "bonus_pct")[0]
    flags.append(
        f"{a.description}: no bonus rate in the table for {y}; enter the bonus percent claimed "
        "on the asset (0 to 100). None assumed."
    )
    return ZERO


def allocate_179(
    assets: list[Asset], classes: Mapping[str, AssetClass], year: int, rates: RateTable
) -> tuple[dict[str, Decimal], list[str], list[TraceLine]]:
    """Sec. 179 allowed per asset placed in service in ``year``: dollar limit reduced dollar
    for dollar above the phase-out, never more than cost; an excess election is cut pro rata.
    The business income limit (Sec. 179(b)(3)) is flagged, not applied."""
    flags: list[str] = []
    t = Tracer("assets")
    eligible = [
        a
        for a in assets
        if a.placed_in_service.year == year
        and classes[a.class_key].sec179_eligible
        and not (a.disposed_on and a.disposed_on.year == year)
    ]
    elected = {a.id: min(max(a.sec179, ZERO), a.cost) for a in eligible if a.sec179 > 0}
    for a in assets:
        if a.sec179 > 0 and a.id not in elected and a.placed_in_service.year == year:
            flags.append(f"{a.description}: Sec. 179 is not allowed for this class or disposal.")
    if not elected:
        return {}, flags, []
    total = sum(elected.values(), ZERO)
    if not rates.has(year, "sec179_limit"):
        flags.append(f"No Sec. 179 limit in the table for {year}; elections taken as entered.")
        return elected, flags, []
    limit, la = rates.amount(year, "sec179_limit")
    phase, pa = rates.amount(year, "sec179_phaseout")
    cost_in_service = sum((a.cost for a in eligible), ZERO)
    reduced = max(limit - max(cost_in_service - phase, ZERO), ZERO)
    allowed = min(total, reduced)
    t.add(
        f"sec179.{year}",
        f"Sec. 179 allowed, property placed in service in {year}",
        allowed,
        "Lesser of elections and (dollar limit - cost over the phase-out threshold)",
        f"Sec. 179(b)(1), (b)(2); {la}; {pa}",
        elected=total,
        limit=limit,
        cost_placed_in_service=cost_in_service,
        phase_out=phase,
    )
    if allowed >= total:
        return elected, flags, t.lines
    flags.append(
        f"Sec. 179 elected {cents(total)} for {year} exceeds the allowable {cents(allowed)}; "
        "the election is reduced pro rata. A carryforward of a business income limit is not "
        "modeled."
    )
    out: dict[str, Decimal] = {}
    given = ZERO
    ids = sorted(elected)
    for i, k in enumerate(ids):
        amt = allowed - given if i == len(ids) - 1 else cents(elected[k] * allowed / total)
        out[k] = amt
        given += amt
    return out, flags, t.lines


def conventions(
    assets: list[Asset], classes: Mapping[str, AssetClass]
) -> tuple[dict[str, str], list[str]]:
    """Convention per asset. Personal property is half-year unless more than 40% of the year's
    depreciable basis was placed in service in the last quarter (Sec. 168(d)(3)); the test
    excludes real property and Sec. 179 amounts and property disposed of in the same year."""
    out: dict[str, str] = {}
    notes: list[str] = []
    by_year: dict[int, list[Asset]] = {}
    for a in assets:
        c = classes[a.class_key]
        if c.convention == "HY":
            by_year.setdefault(a.placed_in_service.year, []).append(a)
        else:
            out[a.id] = c.convention
    for y, group in by_year.items():
        counted = [
            a
            for a in group
            if not (a.disposed_on and a.disposed_on.year == a.placed_in_service.year)
        ]
        total = sum((max(a.cost - a.sec179, ZERO) for a in counted), ZERO)
        q4 = sum(
            (max(a.cost - a.sec179, ZERO) for a in counted if _quarter(a.placed_in_service) == 4),
            ZERO,
        )
        mq = total > 0 and q4 / total > MQ_TEST
        if mq:
            notes.append(
                f"Mid-quarter convention applies to {y} personal property: "
                f"{cents(q4)} of {cents(total)} was placed in service in the last quarter "
                "(Sec. 168(d)(3))."
            )
        for a in group:
            out[a.id] = "MQ" if mq else "HY"
    return out, notes


def compute_depreciation(
    assets: list[Asset],
    classes: Mapping[str, AssetClass],
    year: int,
    rates: RateTable,
) -> DepreciationResult:
    """Depreciation, Sec. 179, bonus and disposals of one entity's assets for ``year``."""
    flags: list[str] = []
    t = Tracer("assets")
    for a in assets:
        if a.class_key not in classes:
            raise ValueError(f"{a.description}: unknown asset class {a.class_key}")
    live = [a for a in assets if a.placed_in_service.year <= year]
    live = [a for a in live if not (a.disposed_on and a.disposed_on.year < year)]
    conv, notes = conventions(assets, classes)
    flags.extend(notes)
    s179_by_year: dict[int, dict[str, Decimal]] = {}
    for y in sorted({a.placed_in_service.year for a in live}):
        alloc, f, tl = allocate_179(assets, classes, y, rates)
        s179_by_year[y] = alloc
        if y == year:
            flags.extend(f)
            t.lines.extend(tl)
    rows: list[AssetYear] = []
    tot179 = tot_bonus = tot_reg = ZERO
    recapture = gain1231 = unrec1250 = ZERO
    for a in sorted(live, key=lambda x: (x.placed_in_service, x.description)):
        c = classes[a.class_key]
        pis_y = a.placed_in_service.year
        disposed_this_year = bool(a.disposed_on and a.disposed_on.year == year)
        same_year_out = disposed_this_year and pis_y == year
        s179 = ZERO if same_year_out else s179_by_year.get(pis_y, {}).get(a.id, ZERO)
        bpct = ZERO if same_year_out else _bonus_pct(a, c, rates, flags)
        bonus = cents((a.cost - s179) * bpct)
        basis = a.cost - s179 - bonus
        cv = conv.get(a.id, c.convention)
        idx = year - pis_y
        if c.method == "NONE":
            yearly: list[Decimal] = []
        elif c.method == "AMORT":
            yearly = amortization_schedule(basis, c.recovery_years, a.placed_in_service)
        else:
            yearly = [
                d
                for d, _ in macrs_schedule(
                    basis, c.recovery_years, c.method, cv, a.placed_in_service
                )
            ]
        prior = sum(yearly[:idx], ZERO)
        this = yearly[idx] if idx < len(yearly) else ZERO
        if disposed_this_year and a.disposed_on is not None:
            if same_year_out:
                this = ZERO
            elif c.method == "AMORT":
                this = cents(this * Decimal(a.disposed_on.month) / TWELVE) if idx else this
            elif idx < len(yearly) - 1 and cv != "NONE":
                this = cents(this * disposal_fraction(cv, a.disposed_on))
        first_year = pis_y == year
        upfront = s179 + bonus
        begin = a.cost - (ZERO if first_year else upfront + prior)
        accumulated = upfront + prior + this
        end = a.cost - accumulated
        row = AssetYear(
            asset_id=a.id,
            description=a.description,
            class_key=a.class_key,
            property_type=c.property_type,
            cost=a.cost,
            convention=cv,
            beginning_basis=begin,
            sec179=s179 if first_year else ZERO,
            bonus=bonus if first_year else ZERO,
            depreciation=this,
            accumulated=accumulated,
            ending_basis=end,
        )
        if disposed_this_year:
            realized = a.sale_price
            g = cents(realized - end)
            rec = ZERO
            u1250 = ZERO
            if g > 0 and c.property_type in ("personal", "intangible"):
                rec = min(g, accumulated)
            elif g > 0 and c.property_type == "real":
                u1250 = min(g, accumulated)
            s1231 = g - rec
            row = replace(
                row,
                disposed=True,
                amount_realized=realized,
                gain=g,
                recapture_1245=rec,
                sec1231=s1231,
                unrecaptured_1250=u1250,
                ending_basis=ZERO,
            )
            recapture += rec
            gain1231 += s1231
            unrec1250 += u1250
        rows.append(row)
        if first_year:
            tot179 += row.sec179
            tot_bonus += row.bonus
        tot_reg += this
    if any(r.bonus for r in rows):
        ba = rates.rate(year, "bonus_pct")[1] if rates.has(year, "bonus_pct") else "Sec. 168(k)"
        t.add(
            "bonus",
            "Bonus depreciation",
            tot_bonus,
            "(Cost - Sec. 179) x bonus percentage, eligible property placed in service this year",
            ba,
            assets=sum(1 for r in rows if r.bonus),
        )
    if tot_reg:
        t.add(
            "macrs",
            "MACRS depreciation and Sec. 197 amortization",
            tot_reg,
            "Declining balance switching to straight line, or straight line, with the asset's "
            "convention; Sec. 197 ratably over 180 months",
            "Sec. 168(b), (c), (d); Sec. 197(a); Rev. Proc. 87-57",
            assets=sum(1 for r in rows if r.depreciation),
        )
    ordinary_gain = recapture
    net1231 = gain1231
    if net1231 < 0:
        ordinary_gain += net1231
        net1231 = ZERO
    if any(r.disposed for r in rows):
        t.add(
            "disposals",
            "Gain (loss) on disposals",
            recapture + gain1231,
            "Amount realized - adjusted basis; Sec. 1245 recapture is ordinary up to depreciation "
            "taken; the rest is Sec. 1231 (net loss ordinary, net gain long-term)",
            "Sec. 1001; Sec. 1245(a); Sec. 1231(a); Sec. 197(f)(7)",
            recapture_1245=recapture,
            sec1231=gain1231,
            unrecaptured_1250=unrec1250,
        )
        if net1231 > 0:
            flags.append(
                "Net Sec. 1231 gain is treated as long-term capital gain; the 5-year lookback "
                "for prior Sec. 1231 losses (Sec. 1231(c)) is not modeled."
            )
    if unrec1250 > 0:
        flags.append(
            f"Unrecaptured Sec. 1250 gain of {cents(unrec1250)} is taxed at up to 25% "
            "(Sec. 1(h)(1)(E)); it is computed here at the regular capital gain rates. Review."
        )
    if rows:
        flags.append(
            "Depreciation assumes a calendar tax year, 100% business use and the general "
            "depreciation system; state decoupling from bonus and Sec. 179 is not modeled."
        )
    return DepreciationResult(
        tax_year=year,
        rows=rows,
        sec179=cents(tot179),
        bonus=cents(tot_bonus),
        regular=cents(tot_reg),
        ordinary_gain=cents(ordinary_gain),
        sec1231_gain=cents(net1231),
        unrecaptured_1250=cents(unrec1250),
        trace=t.lines,
        flags=list(dict.fromkeys(flags)),
    )


def forecast(
    assets: list[Asset],
    classes: Mapping[str, AssetClass],
    years: list[int],
    rates: RateTable,
) -> dict[int, DepreciationResult]:
    return {y: compute_depreciation(assets, classes, y, rates) for y in years}
