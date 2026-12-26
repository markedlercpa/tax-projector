"""Tax compliance workpapers.

Business returns: the year-end trial balance (from the accounting module's month-end balances)
plus book adjusting entries, mapped to tax categories; the Schedule M-1 and M-3 book-to-tax
reconciliation with temporary and permanent differences and a temporary-difference
roll-forward; the fixed asset ledger (tax from the register, book straight-line); state
apportionment; owner basis and Schedule M-2. The return preview runs the same entity engine as
planning on actual year-end amounts.

Individual returns: a document item list per return, uploads, and a pre-calculation that runs
the Form 1040 engine on the amounts keyed from the documents and on K-1s from business returns
prepared in Gameplan.

Everything here is a draft for preparer and reviewer sign-off.
"""

import calendar
import csv
import uuid
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Entity,
    FinBalance,
    FixedAsset,
    OutsideOwner,
    Ownership,
    TaxCategory,
    Taxpayer,
    TaxReturn,
    WpAje,
    WpBookTax,
    WpDocItem,
    WpDocument,
    owner_kind,
)
from app.services.assets import asset_out, engine_asset, load_classes
from app.services.rates import load_rate_table
from ez_engine import (
    EntityInput,
    EntityResult,
    Flow,
    Form1040Input,
    OwnerEdge,
    PLLine,
    RateTable,
    compute_1040,
    compute_depreciation,
    compute_entity,
)
from ez_engine.basis import compute_basis
from ez_engine.compliance import (
    FactorInput,
    M1Item,
    apportion,
    book_straight_line,
    m1_schedule,
)
from ez_engine.money import ZERO, cents

SEED_DIR = Path(__file__).resolve().parents[3] / "seed"
BUSINESS_FORMS = ("1120-S", "1065", "1120")
PL_TYPES = ("Income", "Cost of Goods Sold", "Expense", "Other Income", "Other Expense")
PL_SECTIONS = ("income", "cogs", "expense", "other_income", "other_expense")
INCOME_SECTIONS = ("income", "other_income")
ASSET_TYPES = ("Bank", "Accounts Receivable", "Other Current Asset", "Fixed Asset", "Other Asset")
LIABILITY_TYPES = (
    "Accounts Payable",
    "Credit Card",
    "Other Current Liability",
    "Long Term Liability",
)
SECTIONS_BUSINESS = (
    ("tb", "Trial balance and adjusting entries"),
    ("book_tax", "Book to tax (M-1, M-3)"),
    ("assets", "Fixed asset ledger"),
    ("states", "State apportionment"),
    ("basis", "Basis and capital (M-2)"),
    ("return", "Return preview"),
)
SECTIONS_INDIVIDUAL = (
    ("documents", "Documents received"),
    ("precalc", "Pre-calculation"),
    ("binder", "Prep binder"),
)
STATUSES = ("in_prep", "in_review", "ready", "filed")


def now() -> datetime:
    return datetime.now(UTC)


def amt(v: Any) -> Decimal:
    if v is None or v == "":
        return ZERO
    try:
        return Decimal(str(v).replace(",", "").replace("$", "").strip())
    except InvalidOperation as e:
        raise ValueError(f"{v!r} is not an amount") from e


# Catalogs ------------------------------------------------------------------------------------


@lru_cache
def m_lines() -> tuple[dict[str, str], ...]:
    with (SEED_DIR / "schedule_m_lines.csv").open() as f:
        return tuple(dict(r) for r in csv.DictReader(f))


def lines_for(form: str, schedule: str) -> list[dict[str, str]]:
    return [r for r in m_lines() if r["form"] == form and r["schedule"] == schedule]


def auto_line(form: str, schedule: str, key: str) -> dict[str, str] | None:
    for r in lines_for(form, schedule):
        if r["auto_key"] == key:
            return r
    return None


@lru_cache
def doc_templates() -> tuple[dict[str, Any], ...]:
    out = []
    with (SEED_DIR / "doc_items.csv").open() as f:
        for r in csv.DictReader(f):
            fields = []
            for part in filter(None, r["fields"].split("|")):
                k, _, label = part.partition(":")
                kind = "amount"
                if label.endswith(":text"):
                    label, kind = label[: -len(":text")], "text"
                fields.append({"key": k, "label": label, "kind": kind})
            out.append(
                {
                    "key": r["key"],
                    "category": r["category"],
                    "name": r["name"],
                    "fields": fields,
                    "precalc": r["precalc"] == "yes",
                }
            )
    return tuple(out)


def template(key: str) -> dict[str, Any] | None:
    return next((t for t in doc_templates() if t["key"] == key), None)


# Dates ---------------------------------------------------------------------------------------


def period_end_for(fye_month: int, tax_year: int) -> date:
    """The year end of the tax year that begins in ``tax_year`` (a June 2027 year end is the
    2026 return)."""
    y = tax_year if fye_month == 12 else tax_year + 1
    return date(y, fye_month, calendar.monthrange(y, fye_month)[1])


def _add_months(d: date, n: int, day: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    return date(y, m % 12 + 1, day)


def default_due(form: str, period_end: date) -> tuple[date, str]:
    """Original due date without extension."""
    if form == "1040":
        return _add_months(period_end, 4, 15), "Sec. 6072(a)"
    if form == "1120":
        return _add_months(period_end, 4, 15), "Sec. 6072(a)"
    return _add_months(period_end, 3, 15), "Sec. 6072(b); Sec. 6031"


# Return records ------------------------------------------------------------------------------


def subject_name(db: Session, r: TaxReturn) -> str:
    if r.entity_id:
        e = db.get(Entity, r.entity_id)
        return e.legal_name if e else ""
    t = db.get(Taxpayer, r.taxpayer_id)
    return t.display_name if t else ""


def return_out(db: Session, r: TaxReturn) -> dict[str, Any]:
    sections = SECTIONS_BUSINESS if r.kind == "business" else SECTIONS_INDIVIDUAL
    so = r.signoffs or {}
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id),
        "tax_year": r.tax_year,
        "kind": r.kind,
        "entity_id": str(r.entity_id) if r.entity_id else None,
        "taxpayer_id": str(r.taxpayer_id) if r.taxpayer_id else None,
        "name": subject_name(db, r),
        "return_form": r.return_form,
        "period_end": r.period_end.isoformat(),
        "status": r.status,
        "preparer": r.preparer,
        "reviewer": r.reviewer,
        "due_date": r.due_date.isoformat() if r.due_date else None,
        "settings": r.settings or {},
        "sections": [{"key": k, "label": label, **so.get(k, {})} for k, label in sections],
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def prior_return(db: Session, r: TaxReturn) -> TaxReturn | None:
    q = select(TaxReturn).where(TaxReturn.tax_year == r.tax_year - 1)
    if r.entity_id:
        q = q.where(TaxReturn.entity_id == r.entity_id)
    else:
        q = q.where(TaxReturn.taxpayer_id == r.taxpayer_id)
    return db.scalars(q).first()


def roll_forward(db: Session, r: TaxReturn, prior: TaxReturn, actor: str) -> list[str]:
    """Carry the prior year's closing balances in: temporary differences, owner basis,
    Schedule M-2 and the states list, or the individual document list."""
    notes: list[str] = []
    if r.kind == "business":
        prev = business_workpaper(db, prior)
        settings: dict[str, Any] = dict(r.settings or {})
        settings["inputs"] = {}
        ap = (prior.settings or {}).get("apportionment") or {}
        if ap.get("states"):
            settings["apportionment"] = {
                "everywhere": {},
                "states": [{"state": s.get("state", "")} for s in ap["states"]],
            }
        owners: dict[str, dict[str, str]] = {}
        for b in prev["basis"]["owners"]:
            if b.get("result"):
                res = b["result"]
                owners[b["owner_id"]] = {
                    "beginning_basis": res["ending_stock"],
                    **(
                        {"beginning_debt_basis": res["ending_debt"]}
                        if prior.return_form == "1120-S"
                        else {}
                    ),
                    "prior_suspended_loss": res["loss_suspended"],
                }
        if owners:
            settings["owners"] = owners
            notes.append(f"Beginning basis carried in for {len(owners)} owner(s).")
        settings["m2"] = {"beginning": prev["m2"]["ending"]}
        r.settings = settings
        n = 0
        for row in db.scalars(
            select(WpBookTax).where(WpBookTax.return_id == prior.id, WpBookTax.kind == "temporary")
        ):
            db.add(
                WpBookTax(
                    tenant_id=r.tenant_id,
                    return_id=r.id,
                    position=row.position,
                    description=row.description,
                    kind="temporary",
                    m1_line=row.m1_line,
                    m3_line=row.m3_line,
                    amount=ZERO,
                    beginning_cumulative=cents(row.beginning_cumulative + row.amount),
                    authority=row.authority,
                    note=f"Carried from {prior.tax_year}",
                    created_by=actor,
                )
            )
            n += 1
        if n:
            notes.append(f"{n} temporary difference(s) carried in with their ending balances.")
    else:
        n = 0
        for it in db.scalars(
            select(WpDocItem)
            .where(WpDocItem.return_id == prior.id, WpDocItem.status != "na")
            .order_by(WpDocItem.position)
        ):
            db.add(
                WpDocItem(
                    tenant_id=r.tenant_id,
                    return_id=r.id,
                    position=it.position,
                    item_key=it.item_key,
                    category=it.category,
                    name=it.name,
                    payer=it.payer,
                    linked_entity_id=it.linked_entity_id,
                    updated_by=actor,
                )
            )
            n += 1
        notes.append(f"{n} document item(s) carried from {prior.tax_year}.")
    return notes


# Business: trial balance ---------------------------------------------------------------------


def categories(db: Session) -> dict[str, TaxCategory]:
    return {c.code: c for c in db.scalars(select(TaxCategory))}


def _is_pl(a: Account, cats: dict[str, TaxCategory]) -> bool:
    if a.acct_type in PL_TYPES:
        return True
    c = cats.get(a.tax_category_code or "")
    return c is not None and c.pl_section in PL_SECTIONS


def trial_balance(db: Session, r: TaxReturn, e: Entity) -> dict[str, Any]:
    cats = categories(db)
    accts = {a.id: a for a in db.scalars(select(Account).where(Account.entity_id == e.id))}
    unadj: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    rows_found = 0
    for b in db.scalars(
        select(FinBalance).where(
            FinBalance.entity_id == e.id, FinBalance.period_end == r.period_end
        )
    ):
        unadj[b.account_id] += b.balance
        rows_found += 1
    aje: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for j in db.scalars(select(WpAje).where(WpAje.return_id == r.id)):
        for ln in j.lines:
            try:
                aje[uuid.UUID(ln["account_id"])] += amt(ln["amount"])
            except ValueError:
                continue
    rows = []
    for aid in sorted(set(unadj) | set(aje), key=lambda i: accts[i].name if i in accts else ""):
        a = accts.get(aid)
        if a is None:
            continue
        c = cats.get(a.tax_category_code or "")
        adjusted = cents(unadj[aid] + aje[aid])
        rows.append(
            {
                "account_id": str(aid),
                "name": a.name,
                "acct_type": a.acct_type,
                "category": a.tax_category_code,
                "suggested_category": a.suggested_category_code,
                "category_name": c.name if c else "",
                "pl_section": c.pl_section if c else "",
                "is_pl": _is_pl(a, cats),
                "unadjusted": str(cents(unadj[aid])),
                "aje": str(cents(aje[aid])),
                "adjusted": str(adjusted),
            }
        )
    total = sum((amt(x["adjusted"]) for x in rows), ZERO)
    pl = [x for x in rows if x["is_pl"]]
    book_income = cents(-sum((amt(x["adjusted"]) for x in pl), ZERO))
    unmapped = [
        x["name"]
        for x in pl
        if amt(x["adjusted"]) != 0 and (not x["category"] or x["pl_section"] not in PL_SECTIONS)
    ]

    def group(types: tuple[str, ...]) -> Decimal:
        return cents(sum((amt(x["adjusted"]) for x in rows if x["acct_type"] in types), ZERO))

    assets = group(ASSET_TYPES)
    liabilities = cents(-group(LIABILITY_TYPES))
    equity = cents(-group(("Equity",)))
    return {
        "period_end": r.period_end.isoformat(),
        "loaded": rows_found > 0,
        "rows": rows,
        "out_of_balance": str(cents(total)),
        "book_income": str(book_income),
        "unmapped": unmapped,
        "balance_sheet": {
            "total_assets": str(assets),
            "total_liabilities": str(liabilities),
            "equity_accounts": str(equity),
            "current_year_income": str(book_income),
            "difference": str(cents(assets - liabilities - equity - book_income)),
        },
    }


def pl_lines(db: Session, tb: dict[str, Any]) -> tuple[PLLine, ...]:
    cats = categories(db)
    by_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for x in tb["rows"]:
        if x["is_pl"] and x["category"] and x["pl_section"] in PL_SECTIONS:
            by_cat[x["category"]] += amt(x["adjusted"])
    out = []
    for code, bal in sorted(by_cat.items()):
        c = cats[code]
        value = -bal if c.pl_section in INCOME_SECTIONS else bal
        out.append(PLLine(code, c.name, c.pl_section, c.m1_rule, cents(value)))
    return tuple(out)


def _category_total(tb: dict[str, Any], code: str) -> Decimal:
    return cents(sum((amt(x["adjusted"]) for x in tb["rows"] if x["category"] == code), ZERO))


# Business: fixed asset ledger ----------------------------------------------------------------


def asset_ledger(
    db: Session, r: TaxReturn, e: Entity, rates_all: RateTable, tb: dict[str, Any]
) -> dict[str, Any]:
    assets = list(
        db.scalars(
            select(FixedAsset)
            .where(FixedAsset.entity_id == e.id)
            .order_by(FixedAsset.placed_in_service, FixedAsset.description)
        )
    )
    year = r.tax_year
    in_scope = [a for a in assets if a.placed_in_service <= r.period_end]
    if not in_scope:
        return {"rows": [], "totals": {}, "has_assets": False, "flags": [], "result": None}
    fiscal_flag = (
        [
            "Fiscal year: tax depreciation is computed for the tax year as the register does; "
            "check the year of each asset placed in service after year end of the calendar year."
        ]
        if r.period_end.month != 12
        else []
    )
    classes = load_classes(db)
    res = compute_depreciation(
        [engine_asset(asset_out(a)) for a in in_scope], classes, year, rates_all
    )
    by_id = {row.asset_id: row for row in res.rows}
    rows = []
    t: dict[str, Decimal] = defaultdict(lambda: ZERO)
    flags = list(res.flags) + fiscal_flag
    for a in in_scope:
        ty = by_id.get(str(a.id))
        if ty is None:  # disposed in an earlier year
            continue
        tax_cur = ty.total_deduction
        tax_end = ty.accumulated
        tax_begin = cents(tax_end - tax_cur)
        if a.book_method == "tax":
            b_begin, b_cur, b_end = tax_begin, tax_cur, tax_end
        elif a.book_method == "sl":
            if not a.book_life_months:
                flags.append(f"{a.description}: straight-line book method has no book life.")
                b_begin = b_cur = b_end = ZERO
            else:
                bd = book_straight_line(
                    a.cost, a.placed_in_service, a.book_life_months, r.period_end, a.disposed_on
                )
                b_begin, b_cur, b_end = (
                    bd.beginning_accumulated,
                    bd.current,
                    bd.ending_accumulated,
                )
        else:
            b_begin = b_cur = b_end = ZERO
        disposed = bool(
            a.disposed_on and a.disposed_on <= r.period_end and a.disposed_on.year >= year
        )
        book_gain = cents(a.sale_price - (a.cost - b_end)) if disposed else ZERO
        row = {
            "asset_id": str(a.id),
            "description": a.description,
            "class_key": a.class_key,
            "placed_in_service": a.placed_in_service.isoformat(),
            "cost": str(a.cost),
            "book_method": a.book_method,
            "book_life_months": a.book_life_months,
            "tax_begin": str(tax_begin),
            "sec179": str(ty.sec179),
            "bonus": str(ty.bonus),
            "macrs": str(ty.depreciation),
            "tax_current": str(cents(tax_cur)),
            "tax_end": str(tax_end),
            "book_begin": str(b_begin),
            "book_current": str(b_cur),
            "book_end": str(b_end),
            "disposed": disposed,
            "sale_price": str(a.sale_price),
            "tax_gain": str(ty.gain),
            "book_gain": str(book_gain),
        }
        rows.append(row)
        for k in ("cost",):
            t[k] += a.cost
        t["tax_begin"] += tax_begin
        t["tax_current"] += tax_cur
        t["tax_end"] += tax_end
        t["book_begin"] += b_begin
        t["book_current"] += b_cur
        t["book_end"] += b_end
        t["tax_gain"] += ty.gain
        t["book_gain"] += book_gain
        t["cost_begin"] += a.cost if a.placed_in_service.year < year else ZERO
        t["cost_end"] += ZERO if disposed else a.cost
    tb_dep = _category_total(tb, "EXP_DEPRECIATION")
    variance = cents(tb_dep - t["book_current"])
    if variance:
        flags.append(
            f"Book depreciation in the ledger ({cents(t['book_current'])}) differs from "
            f"depreciation expense on the trial balance ({tb_dep}) by {variance}."
        )
    return {
        "rows": rows,
        "totals": {k: str(cents(v)) for k, v in t.items()}
        | {"tb_depreciation": str(tb_dep), "tb_variance": str(variance)},
        "has_assets": True,
        "flags": flags,
        "result": res,
    }


# Business: owners ----------------------------------------------------------------------------


def owners_of(db: Session, e: Entity) -> list[tuple[OwnerEdge, Ownership]]:
    out = []
    for o in db.scalars(
        select(Ownership).where(Ownership.owned_entity_id == e.id).order_by(Ownership.id)
    ):
        kind = owner_kind(o)
        name, otype = "", ""
        if o.owner_taxpayer_id:
            t = db.get(Taxpayer, o.owner_taxpayer_id)
            name = t.display_name if t else ""
        elif o.owner_entity_id:
            oe = db.get(Entity, o.owner_entity_id)
            name = oe.legal_name if oe else ""
        elif o.owner_outside_id:
            oo = db.get(OutsideOwner, o.owner_outside_id)
            name, otype = (oo.name, oo.owner_type) if oo else ("", "other")
        oid = str(o.owner_taxpayer_id or o.owner_entity_id or o.owner_outside_id)
        out.append(
            (
                OwnerEdge(
                    oid,
                    name,
                    kind,
                    o.profit_pct,
                    o.material_participation,
                    o.limited_partner,
                    otype,
                ),
                o,
            )
        )
    return out


# Business: the workpaper ---------------------------------------------------------------------


def book_tax_rows(db: Session, r: TaxReturn) -> list[WpBookTax]:
    return list(
        db.scalars(
            select(WpBookTax)
            .where(WpBookTax.return_id == r.id)
            .order_by(WpBookTax.position, WpBookTax.created_at)
        )
    )


def _line_side(form: str, line: str) -> dict[str, str] | None:
    return next((x for x in lines_for(form, "M1") if x["line"] == line), None)


def business_workpaper(db: Session, r: TaxReturn) -> dict[str, Any]:
    e = db.get(Entity, r.entity_id)
    assert e is not None
    form = r.return_form
    year = r.tax_year
    rates = load_rate_table(db, year)
    rates_all = load_rate_table(db, year, all_years=True)
    settings = r.settings or {}
    flags: list[str] = []
    tb = trial_balance(db, r, e)
    ledger = asset_ledger(db, r, e, rates_all, tb)
    manual = book_tax_rows(db, r)

    # Book gain on disposals is in book income; the register's tax gain replaces it.
    book_gain = amt(ledger["totals"].get("book_gain")) if ledger["has_assets"] else ZERO
    other_bt = cents(sum((m.amount for m in manual), ZERO) - book_gain)
    inputs: dict[str, Decimal] = {}
    for k, v in (settings.get("inputs") or {}).items():
        try:
            inputs[k] = amt(v)
        except ValueError:
            flags.append(f"Entity input {k} is not an amount and was ignored.")
    if other_bt:
        inputs["other_book_tax_adjustments"] = other_bt
    dep = ledger.get("result")
    if dep is not None:
        inputs["register_tax_depreciation"] = dep.total
        inputs["register_ordinary_gain"] = dep.ordinary_gain
        inputs["register_1231_gain"] = dep.sec1231_gain
    owners = owners_of(db, e)
    if not owners:
        flags.append(
            "No owners are visible here. Owners are recorded on the family that owns the "
            "company: open this return from that family to see the K-1s and basis."
        )
    if any(o.owner_kind == "entity" for o, _ in owners):
        flags.append(
            "An owner is an entity: its K-1 is computed here, but tiered flows into the "
            "owner's own return are not linked yet."
        )
    lines = pl_lines(db, tb)
    er: EntityResult | None = None
    calc_error = ""
    try:
        er = compute_entity(
            EntityInput(
                entity_id=str(e.id),
                entity_name=e.legal_name,
                return_form=form,
                tax_year=year,
                lines=lines,
                owners=tuple(o for o, _ in owners),
                state=e.state,
                sstb=e.sstb,
                ptet_elected=e.ptet_elected,
                inputs=inputs,
            ),
            rates,
        )
    except Exception as ex:  # rate rows missing or a structure problem: show, don't crash
        calc_error = str(ex)
        flags.append(f"The return preview could not be computed: {calc_error}")

    book_income = amt(tb["book_income"])
    # Schedule M-1 items
    items: list[M1Item] = []

    def auto(key: str, label: str, amount: Decimal, kind: str, side_key: str) -> None:
        ln = auto_line(form, "M1", side_key)
        if ln is None or not amount:
            return
        items.append(M1Item(key, label, ln["line"], ln["side"], cents(amount), kind, "computed"))

    if er is not None:
        auto(
            "meals",
            "Meals and entertainment not deductible",
            er.meals_nondeductible + er.entertainment_nondeductible,
            "permanent",
            "meals",
        )
        if form == "1065":
            auto(
                "gp",
                "Guaranteed payments",
                er.guaranteed_payments,
                "presentation",
                "guaranteed_payments",
            )
    dep_effect = ZERO
    if dep is not None:
        dep_effect = cents(_category_total(tb, "EXP_DEPRECIATION") - dep.total)
        auto(
            "depreciation",
            "Depreciation: books over tax" if dep_effect > 0 else "Depreciation: tax over books",
            dep_effect,
            "temporary",
            "depreciation_add" if dep_effect > 0 else "depreciation_subtract",
        )
        tax_gain = cents(dep.ordinary_gain + dep.sec1231_gain)
        gain_effect = cents(tax_gain - book_gain)
        auto(
            "disposals",
            "Gain on disposals: tax over books"
            if gain_effect > 0
            else "Gain on disposals: books over tax",
            gain_effect,
            "temporary",
            "other_add_income" if gain_effect > 0 else "other_subtract_income",
        )
    for m in manual:
        ln = _line_side(form, m.m1_line)
        side = ln["side"] if ln else ("add" if m.amount >= 0 else "subtract")
        if ln is None:
            flags.append(f"{m.description}: line {m.m1_line} is not a {form} Schedule M-1 line.")
        items.append(M1Item(str(m.id), m.description, m.m1_line, side, m.amount, m.kind, "manual"))
    m1 = m1_schedule(book_income, items)
    flags.extend(m1.flags)

    expected: Decimal | None = None
    expected_label = ""
    if er is not None:
        sep = er.separately_stated
        if form == "1120":
            tr = next((x for x in er.trace if x.key.endswith("taxable_income_before_nol")), None)
            expected = tr.value if tr else None
            expected_label = "Taxable income before NOL and special deductions"
        else:
            expected = cents(
                er.ordinary_business_income
                + sep.get("interest", ZERO)
                + sep.get("dividends", ZERO)
                + sep.get("capital_gain", ZERO)
                + sep.get("rental", ZERO)
                - sep.get("charitable", ZERO)
                + (er.guaranteed_payments if form == "1065" else ZERO)
            )
            expected_label = (
                "Analysis of Net Income (Loss), line 1"
                if form == "1065"
                else "Schedule K, line 18 (income/loss reconciliation)"
            )
    tie = None if expected is None else cents(m1.income_per_return - expected)
    if tie:
        flags.append(
            f"Schedule M-1 ends at {m1.income_per_return}; the return computes {expected} "
            f"({expected_label}). Difference {tie}: check items the engine treats differently, "
            "such as the charitable limit, Sec. 179 or separately stated amounts."
        )

    # Schedule M-3 classification
    total_assets = amt(tb["balance_sheet"]["total_assets"])
    m3_required = False
    m3_reason = ""
    if rates.has(year, "m3_total_assets_threshold"):
        th, th_auth = rates.amount(year, "m3_total_assets_threshold")
        if total_assets >= th:
            m3_required, m3_reason = True, f"Total assets {total_assets} >= {th} ({th_auth})"
    if form == "1065" and rates.has(year, "m3_receipts_threshold_1065"):
        rt, rt_auth = rates.amount(year, "m3_receipts_threshold_1065")
        receipts = sum((ln.fy_projection for ln in lines if ln.pl_section in INCOME_SECTIONS), ZERO)
        if receipts >= rt:
            m3_required, m3_reason = True, f"Total receipts {receipts} >= {rt} ({rt_auth})"
    m3_cat = {x["line"]: x for x in lines_for(form, "M3")}
    m3: dict[str, dict[str, Any]] = {}

    def m3_add(line: str, temp: Decimal, perm: Decimal, book: Decimal | None) -> None:
        if not line:
            return
        info = m3_cat.get(line, {"label": line, "side": ""})
        row = m3.setdefault(
            line,
            {
                "line": line,
                "label": info["label"],
                "part": "II" if line.startswith("II-") else "III",
                "temporary": ZERO,
                "permanent": ZERO,
                "book_amount": None,
            },
        )
        row["temporary"] += temp
        row["permanent"] += perm
        if book is not None:
            row["book_amount"] = (row["book_amount"] or ZERO) + book

    for it in items:
        if it.source == "computed":
            key = {
                "meals": "meals",
                "gp": "guaranteed_payments",
                "depreciation": "depreciation",
                "disposals": "disposals",
            }.get(it.key, "")
            ln = auto_line(form, "M3", key) if key else None
            if ln:
                perm = it.amount if it.kind == "permanent" else ZERO
                temp = it.amount if it.kind == "temporary" else ZERO
                m3_add(ln["line"], temp, perm, None)
    for m in manual:
        m3_add(
            m.m3_line,
            m.amount if m.kind == "temporary" else ZERO,
            m.amount if m.kind == "permanent" else ZERO,
            m.book_amount,
        )
    m3_rows = [
        {
            **v,
            "temporary": str(cents(v["temporary"])),
            "permanent": str(cents(v["permanent"])),
            "book_amount": None if v["book_amount"] is None else str(cents(v["book_amount"])),
        }
        for v in sorted(m3.values(), key=lambda v: (v["part"], _line_no(v["line"])))
    ]
    unclassified = [m.description for m in manual if not m.m3_line]

    # Temporary difference roll-forward
    temps = []
    if ledger["has_assets"]:
        t = ledger["totals"]
        b_beg = amt(t["book_begin"]) - amt(t["tax_begin"])
        temps.append(
            {
                "key": "depreciation",
                "description": "Accumulated depreciation: books less tax",
                "beginning": str(cents(b_beg)),
                "current": str(dep_effect),
                "ending": str(cents(b_beg + dep_effect)),
                "source": "computed",
            }
        )
    for m in manual:
        if m.kind == "temporary":
            temps.append(
                {
                    "key": str(m.id),
                    "description": m.description,
                    "beginning": str(m.beginning_cumulative),
                    "current": str(m.amount),
                    "ending": str(cents(m.beginning_cumulative + m.amount)),
                    "source": "manual",
                }
            )

    # State apportionment
    ap = settings.get("apportionment") or {}
    ev = ap.get("everywhere") or {}
    everywhere = FactorInput(
        amt(ev.get("sales")),
        amt(ev.get("payroll")),
        amt(ev.get("property_begin")),
        amt(ev.get("property_end")),
    )
    base = m1.income_per_return
    states_out = []
    for s in ap.get("states") or []:
        st = str(s.get("state", "")).upper()
        weights: dict[str, Decimal] = {}
        auths: list[str] = []
        for f in ("sales", "payroll", "property"):
            key = f"apportion_{f}_weight"
            if rates.has(year, key, jurisdiction=st):
                w, a = rates.rate(year, key, jurisdiction=st)
                weights[f] = w
                if a not in auths:
                    auths.append(a)
        if not weights:
            states_out.append(
                {
                    "state": st,
                    "inputs": s,
                    "result": None,
                    "flags": [
                        f"No apportionment formula on file for {st}; add it to the rate table."
                    ],
                }
            )
            continue
        res = apportion(
            st,
            FactorInput(
                amt(s.get("sales")),
                amt(s.get("payroll")),
                amt(s.get("property_begin")),
                amt(s.get("property_end")),
            ),
            everywhere,
            weights,
            "; ".join(auths),
        )
        states_out.append(
            {
                "state": st,
                "inputs": s,
                "result": res.as_dict(),
                "apportioned_income": None if res.pct is None else str(cents(base * res.pct)),
                "flags": res.flags,
            }
        )
    receipts_books = cents(
        sum((ln.fy_projection for ln in lines if ln.category_code == "INC_GROSS_RECEIPTS"), ZERO)
        - sum((ln.fy_projection for ln in lines if ln.category_code == "INC_RETURNS"), ZERO)
    )
    payroll_books = cents(
        sum(
            (
                ln.fy_projection
                for ln in lines
                if ln.category_code in ("EXP_SALARIES", "EXP_OFFICER_COMP")
            ),
            ZERO,
        )
    )
    suggestions = {
        "sales": str(receipts_books),
        "payroll": str(payroll_books),
        "property_begin": ledger["totals"].get("cost_begin", "0"),
        "property_end": ledger["totals"].get("cost_end", "0"),
    }

    # Basis and M-2. Expenses on the books that are never deductible (a permanent add-back on an
    # "other expenses" line, such as penalties) reduce basis, AAA and tax capital.
    nd_keys = {"other_add", "meals"}
    nd_lines = {x["line"] for x in lines_for(form, "M1") if x["auto_key"] in nd_keys}
    other_nd = cents(
        sum(
            (m.amount for m in manual if m.kind == "permanent" and m.m1_line in nd_lines),
            ZERO,
        )
    )
    distributions_books = _category_total(tb, "BS_DISTRIBUTIONS")
    owner_inputs_all = settings.get("owners") or {}
    basis_rows = []
    if er is not None and form in ("1120-S", "1065"):
        by_owner = {f.owner_id: f for f in er.flows}
        for edge, _ in owners:
            fl = by_owner.get(edge.owner_id)
            oi_raw = owner_inputs_all.get(edge.owner_id) or {}
            oi = {k: amt(v) for k, v in oi_raw.items() if v not in (None, "")}
            if other_nd and "other_nondeductible" not in oi:
                oi["other_nondeductible"] = cents(other_nd * edge.profit_pct / 100)
            dist_source = "entered"
            if "distributions" not in oi and distributions_books:
                oi["distributions"] = cents(distributions_books * edge.profit_pct / 100)
                dist_source = "books, by ownership percentage"
            res_b = compute_basis(fl, er, edge.owner_name, oi) if fl is not None else None
            basis_rows.append(
                {
                    "owner_id": edge.owner_id,
                    "owner_name": edge.owner_name,
                    "owner_kind": edge.owner_kind,
                    "profit_pct": str(edge.profit_pct),
                    "inputs": oi_raw,
                    "distributions_source": dist_source,
                    "k1": None
                    if fl is None
                    else {
                        "ordinary_income": str(fl.ordinary_income),
                        "guaranteed_payments": str(fl.guaranteed_payments),
                        "interest": str(fl.interest),
                        "ordinary_dividends": str(fl.ordinary_dividends),
                        "st_capital_gain": str(fl.st_capital_gain),
                        "lt_capital_gain": str(fl.lt_capital_gain),
                        "rental_income": str(fl.rental_income),
                        "charitable": str(fl.charitable),
                    },
                    "result": res_b.as_dict() if res_b else None,
                }
            )
    m2 = schedule_m2(
        other_nd,
        form,
        settings,
        er,
        book_income,
        m1.income_per_return,
        distributions_books,
        owner_inputs_all,
    )

    checks = []
    checks.append(
        {
            "key": "tb_loaded",
            "ok": tb["loaded"],
            "label": f"Trial balance loaded for {r.period_end.isoformat()}",
        }
    )
    checks.append(
        {
            "key": "tb_balances",
            "ok": amt(tb["out_of_balance"]) == 0,
            "label": f"Trial balance balances (difference {tb['out_of_balance']})",
        }
    )
    checks.append(
        {
            "key": "mapped",
            "ok": not tb["unmapped"],
            "label": f"Income and expense accounts mapped ({len(tb['unmapped'])} not mapped)",
        }
    )
    checks.append(
        {
            "key": "m1_ties",
            "ok": not tie and er is not None,
            "label": "Schedule M-1 ties to the return",
        }
    )
    if ledger["has_assets"]:
        checks.append(
            {
                "key": "dep_ties",
                "ok": amt(ledger["totals"]["tb_variance"]) == 0,
                "label": "Ledger book depreciation ties to the trial balance",
            }
        )
    if m3_required:
        checks.append(
            {
                "key": "m3_classified",
                "ok": not unclassified,
                "label": f"Schedule M-3 lines assigned ({len(unclassified)} rows without one)",
            }
        )
    checks.append(
        {
            "key": "rates",
            "ok": rates.verified,
            "label": "Rate table verified by a Partner for the tax year",
        }
    )
    so = r.signoffs or {}
    for k, label in SECTIONS_BUSINESS:
        checks.append(
            {
                "key": f"signoff_{k}",
                "ok": bool(so.get(k, {}).get("reviewed_by")),
                "label": f"Reviewed: {label}",
            }
        )

    return {
        "return": return_out(db, r),
        "entity": {
            "id": str(e.id),
            "name": e.legal_name,
            "state": e.state,
            "fye_month": e.fye_month,
        },
        "trial_balance": tb,
        "ajes": [aje_out(j) for j in ajes(db, r)],
        "book_tax_rows": [book_tax_out(m) for m in manual],
        "m1": m1.as_dict()
        | {
            "expected": None if expected is None else str(expected),
            "expected_label": expected_label,
            "difference": None if tie is None else str(tie),
        },
        "m3": {
            "required": m3_required,
            "reason": m3_reason,
            "rows": m3_rows,
            "unclassified": unclassified,
        },
        "temporary": temps,
        "assets": {k: v for k, v in ledger.items() if k != "result"},
        "apportionment": {
            "everywhere": ev,
            "states": states_out,
            "suggestions": suggestions,
            "base_income": str(base),
        },
        "basis": {"owners": basis_rows, "distributions_books": str(distributions_books)},
        "m2": m2,
        "preview": er.as_dict() if er is not None else None,
        "catalog": {"m1": lines_for(form, "M1"), "m3": lines_for(form, "M3")},
        "checks": checks,
        "flags": flags + ledger["flags"],
        "rates_verified": rates.verified,
        "draft_notice": (
            "Draft for preparer and reviewer sign-off. A qualified team member reviews every "
            "number, citation and conclusion before it goes to a client or into the tax software."
        ),
    }


def _line_no(line: str) -> tuple[int, str]:
    num = line.split("-")[-1]
    digits = "".join(ch for ch in num if ch.isdigit())
    return (int(digits) if digits else 0, num)


def schedule_m2(
    other_nd: Decimal,
    form: str,
    settings: dict[str, Any],
    er: EntityResult | None,
    book_income: Decimal,
    income_per_return: Decimal,
    distributions: Decimal,
    owner_inputs: dict[str, Any],
) -> dict[str, Any]:
    m2s = settings.get("m2") or {}
    beginning = amt(m2s.get("beginning"))
    rows: list[dict[str, str]] = []
    if form == "1120-S":
        sep = er.separately_stated if er else {}
        obi = er.ordinary_business_income if er else ZERO
        income_items = [
            obi,
            sep.get("interest", ZERO),
            sep.get("dividends", ZERO),
            sep.get("capital_gain", ZERO),
            sep.get("rental", ZERO),
        ]
        increases = cents(sum((x for x in income_items if x > 0), ZERO))
        losses = cents(sum((-x for x in income_items if x < 0), ZERO) + sep.get("charitable", ZERO))
        nondeductible = cents(
            (er.meals_nondeductible + er.entertainment_nondeductible if er else ZERO) + other_nd
        )
        before = beginning + increases - losses - nondeductible
        dist = min(distributions, max(before, ZERO))
        ending = cents(before - dist)
        rows = [
            {"label": "Balance at beginning of year", "amount": str(beginning)},
            {"label": "Ordinary income and other additions", "amount": str(increases)},
            {"label": "Losses and deductions", "amount": str(-losses)},
            {"label": "Other reductions (nondeductible expenses)", "amount": str(-nondeductible)},
            {"label": "Distributions (limited to AAA)", "amount": str(-cents(dist))},
            {"label": "Balance at end of year", "amount": str(ending)},
        ]
        title = "Schedule M-2: accumulated adjustments account"
        authority = "Sec. 1368(e)(1); Reg. 1.1368-2; Form 1120-S Schedule M-2"
        note = (
            "Distributions over AAA are not split into earnings and profits or other "
            "adjustments; the AAA ordering rule for net negative adjustments "
            "(Sec. 1368(e)(1)(C)) is not applied."
        )
    elif form == "1065":
        contributed = cents(
            sum((amt((v or {}).get("capital_contributions")) for v in owner_inputs.values()), ZERO)
        )
        nd = cents(
            (er.meals_nondeductible + er.entertainment_nondeductible if er else ZERO) + other_nd
        )
        ending = cents(beginning + contributed + income_per_return - nd - distributions)
        rows = [
            {"label": "Balance at beginning of year", "amount": str(beginning)},
            {"label": "Capital contributed", "amount": str(contributed)},
            {"label": "Net income (loss) per return", "amount": str(income_per_return)},
            {"label": "Other decreases (nondeductible expenses)", "amount": str(-nd)},
            {"label": "Distributions", "amount": str(-distributions)},
            {"label": "Balance at end of year", "amount": str(ending)},
        ]
        title = "Schedule M-2: partners' capital accounts (tax basis)"
        authority = "Form 1065 Schedule M-2 and Schedule K-1 item L instructions (tax basis method)"
        note = "Tax-exempt income is not separately reported."
    else:
        ending = cents(beginning + book_income - distributions)
        rows = [
            {"label": "Balance at beginning of year", "amount": str(beginning)},
            {"label": "Net income (loss) per books", "amount": str(book_income)},
            {"label": "Distributions", "amount": str(-distributions)},
            {"label": "Balance at end of year", "amount": str(ending)},
        ]
        title = "Schedule M-2: unappropriated retained earnings"
        authority = "Form 1120 Schedule M-2"
        note = ""
    return {
        "title": title,
        "rows": rows,
        "ending": str(ending),
        "authority": authority,
        "note": note,
    }


def ajes(db: Session, r: TaxReturn) -> list[WpAje]:
    return list(db.scalars(select(WpAje).where(WpAje.return_id == r.id).order_by(WpAje.number)))


def aje_out(j: WpAje) -> dict[str, Any]:
    return {
        "id": str(j.id),
        "number": j.number,
        "description": j.description,
        "lines": j.lines,
        "created_by": j.created_by,
        "created_at": j.created_at.isoformat(),
    }


def book_tax_out(m: WpBookTax) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "position": m.position,
        "description": m.description,
        "kind": m.kind,
        "m1_line": m.m1_line,
        "m3_line": m.m3_line,
        "amount": str(m.amount),
        "beginning_cumulative": str(m.beginning_cumulative),
        "ending_cumulative": str(cents(m.beginning_cumulative + m.amount)),
        "book_amount": None if m.book_amount is None else str(m.book_amount),
        "authority": m.authority,
        "note": m.note,
    }


# Individual returns --------------------------------------------------------------------------


def doc_items(db: Session, r: TaxReturn) -> list[WpDocItem]:
    return list(
        db.scalars(
            select(WpDocItem)
            .where(WpDocItem.return_id == r.id)
            .order_by(WpDocItem.position, WpDocItem.updated_at)
        )
    )


def documents(db: Session, r: TaxReturn) -> list[WpDocument]:
    return list(
        db.scalars(
            select(WpDocument).where(WpDocument.return_id == r.id).order_by(WpDocument.created_at)
        )
    )


def document_out(d: WpDocument) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "item_id": str(d.item_id) if d.item_id else None,
        "name": d.name,
        "media_type": d.media_type,
        "size": d.size,
        "uploaded_by": d.uploaded_by,
        "created_at": d.created_at.isoformat(),
    } | sp_out(d)


def sp_out(o: Any) -> dict[str, Any]:
    return {
        "sharepoint": {
            "status": o.sp_status or "",
            "url": o.sp_url,
            "error": o.sp_error,
            "synced_at": o.sp_synced_at.isoformat() if o.sp_synced_at else None,
        }
    }


def item_out(it: WpDocItem, docs: list[WpDocument]) -> dict[str, Any]:
    t = template(it.item_key)
    return {
        "id": str(it.id),
        "position": it.position,
        "item_key": it.item_key,
        "category": it.category,
        "name": it.name,
        "payer": it.payer,
        "status": it.status,
        "data": it.data or {},
        "fields": t["fields"] if t else [],
        "in_precalc": bool(t and t["precalc"]),
        "linked_entity_id": str(it.linked_entity_id) if it.linked_entity_id else None,
        "note": it.note,
        "documents": [document_out(d) for d in docs if d.item_id == it.id],
        "updated_by": it.updated_by,
        "updated_at": it.updated_at.isoformat(),
    }


STANDARD_ITEMS = (
    "prior_return",
    "engagement",
    "w2",
    "int",
    "div",
    "brokerage",
    "mortgage",
    "property_tax",
    "charity",
    "estimates",
    "id",
    "bank",
)


def seed_items(db: Session, r: TaxReturn, tp: Taxpayer, actor: str) -> int:
    """The standard list plus one K-1 per entity the taxpayer owns."""
    pos = 0
    for key in STANDARD_ITEMS:
        t = template(key)
        if t is None:
            continue
        pos += 10
        db.add(
            WpDocItem(
                tenant_id=r.tenant_id,
                return_id=r.id,
                position=pos,
                item_key=key,
                category=t["category"],
                name=t["name"],
                updated_by=actor,
            )
        )
    k1 = template("k1")
    assert k1 is not None
    for o in db.scalars(select(Ownership).where(Ownership.owner_taxpayer_id == tp.id)):
        e = db.get(Entity, o.owned_entity_id)
        if e is None or e.return_form not in BUSINESS_FORMS:
            continue
        pos += 10
        db.add(
            WpDocItem(
                tenant_id=r.tenant_id,
                return_id=r.id,
                position=pos,
                item_key="k1",
                category=k1["category"],
                name=f"Schedule K-1 ({e.return_form})",
                payer=e.legal_name,
                linked_entity_id=e.id,
                updated_by=actor,
            )
        )
    return pos


def linked_k1(db: Session, entity_id: uuid.UUID, year: int, taxpayer_id: str) -> Flow | None:
    """The taxpayer's K-1 from the entity's business return prepared in Gameplan, if any."""
    br = db.scalars(
        select(TaxReturn).where(TaxReturn.entity_id == entity_id, TaxReturn.tax_year == year)
    ).first()
    if br is None:
        return None
    wp = _business_result(db, br)
    if wp is None:
        return None
    return next((f for f in wp.flows if f.owner_id == taxpayer_id), None)


def _business_result(db: Session, br: TaxReturn) -> EntityResult | None:
    """Recompute the entity result of a business return (no caching: always current)."""
    e = db.get(Entity, br.entity_id)
    if e is None:
        return None
    rates = load_rate_table(db, br.tax_year)
    rates_all = load_rate_table(db, br.tax_year, all_years=True)
    tb = trial_balance(db, br, e)
    if not tb["loaded"]:
        return None
    ledger = asset_ledger(db, br, e, rates_all, tb)
    manual = book_tax_rows(db, br)
    book_gain = amt(ledger["totals"].get("book_gain")) if ledger["has_assets"] else ZERO
    inputs = {k: amt(v) for k, v in ((br.settings or {}).get("inputs") or {}).items()}
    other = cents(sum((m.amount for m in manual), ZERO) - book_gain)
    if other:
        inputs["other_book_tax_adjustments"] = other
    dep = ledger.get("result")
    if dep is not None:
        inputs["register_tax_depreciation"] = dep.total
        inputs["register_ordinary_gain"] = dep.ordinary_gain
        inputs["register_1231_gain"] = dep.sec1231_gain
    try:
        return compute_entity(
            EntityInput(
                str(e.id),
                e.legal_name,
                br.return_form,
                br.tax_year,
                pl_lines(db, tb),
                tuple(o for o, _ in owners_of(db, e)),
                e.state,
                e.sstb,
                e.ptet_elected,
                inputs,
            ),
            rates,
        )
    except Exception:
        return None


K1_FIELDS = (
    "ordinary_income",
    "guaranteed_payments",
    "interest",
    "ordinary_dividends",
    "qualified_dividends",
    "st_capital_gain",
    "lt_capital_gain",
    "rental_income",
    "charitable",
)


def individual_workpaper(db: Session, r: TaxReturn) -> dict[str, Any]:
    tp = db.get(Taxpayer, r.taxpayer_id)
    assert tp is not None
    items = doc_items(db, r)
    docs = documents(db, r)
    flags: list[str] = []
    inputs: dict[str, Decimal] = defaultdict(lambda: ZERO)
    w2 = ZERO
    flows: list[Flow] = []
    k1_rows = []
    for it in items:
        if it.status == "na":
            continue
        data = it.data or {}
        t = template(it.item_key)
        if it.item_key == "k1":
            linked = None
            if it.linked_entity_id:
                linked = linked_k1(db, it.linked_entity_id, r.tax_year, str(tp.id))
            entered = any(data.get(k) not in (None, "") for k in K1_FIELDS)
            if entered:
                f = Flow(
                    source_id=str(it.id),
                    source_name=it.payer or it.name,
                    source_form=str(data.get("form") or "1065"),
                    source_state="",
                    owner_id=str(tp.id),
                    owner_kind="taxpayer",
                    profit_pct=Decimal(100),
                    **{k: amt(data.get(k)) for k in K1_FIELDS},  # type: ignore[arg-type]
                )
                source = "entered from the K-1"
                if linked is not None:
                    flags.append(
                        f"{it.payer or it.name}: K-1 amounts entered by hand replace the "
                        "Gameplan business return."
                    )
                    f = replace(f, source_form=linked.source_form, qbi_items=linked.qbi_items)
                else:
                    flags.append(
                        f"{it.payer or it.name}: K-1 entered by hand; the Sec. 199A deduction "
                        "for it is not computed without the entity's QBI detail."
                    )
            elif linked is not None:
                f, source = linked, "Gameplan business return"
            else:
                if it.status in ("received", "reviewed") or it.linked_entity_id:
                    flags.append(
                        f"{it.payer or it.name}: no K-1 amounts yet (no Gameplan business return "
                        "with a loaded trial balance, and nothing entered)."
                    )
                continue
            flows.append(f)
            k1_rows.append(
                {
                    "item_id": str(it.id),
                    "name": it.payer or it.name,
                    "source": source,
                    "ordinary_income": str(f.ordinary_income),
                    "guaranteed_payments": str(f.guaranteed_payments),
                    "interest": str(f.interest),
                    "dividends": str(f.ordinary_dividends),
                    "capital_gain": str(cents(f.st_capital_gain + f.lt_capital_gain)),
                    "rental_income": str(f.rental_income),
                }
            )
            continue
        if t is None or not t["precalc"]:
            continue
        for fdef in t["fields"]:
            v = data.get(fdef["key"])
            if v in (None, "") or fdef["kind"] == "text":
                continue
            try:
                value = amt(v)
            except ValueError:
                flags.append(f"{it.name}: {fdef['label']} is not an amount.")
                continue
            if fdef["key"] == "w2_wages":
                w2 += value
            else:
                inputs[fdef["key"]] += value
    for k in list(inputs):
        inputs[k] = cents(inputs[k])
    outstanding = [
        it.name + (f" ({it.payer})" if it.payer else "") for it in items if it.status == "requested"
    ]
    no_amounts = [
        it.name
        for it in items
        if it.status in ("received", "reviewed")
        and it.item_key != "k1"
        and (template(it.item_key) or {}).get("precalc")
        and not any(
            (it.data or {}).get(f["key"]) not in (None, "")
            for f in (template(it.item_key) or {"fields": []})["fields"]
            if f["kind"] == "amount"
        )
    ]
    rates = load_rate_table(db, r.tax_year)
    result: dict[str, Any] | None = None
    try:
        res = compute_1040(
            Form1040Input(
                taxpayer_id=str(tp.id),
                taxpayer_name=tp.display_name,
                tax_year=r.tax_year,
                filing_status=tp.filing_status,
                # W-2 box 1 already excludes elective deferrals (box 12 D/E); the engine
                # starts from gross pay and subtracts deferrals within the Sec. 402(g)
                # limit, so gross box 1 back up here to avoid subtracting them twice.
                w2_wages=cents(w2 + inputs.get("elective_deferrals", ZERO)),
                flows=tuple(flows),
                state=tp.state,
                inputs=dict(inputs),
            ),
            rates,
        )
        result = res.as_dict() | {"lines": {k: str(v) for k, v in res.lines.items()}}
        flags.extend(res.flags)
    except Exception as ex:
        flags.append(f"The pre-calculation could not be computed: {ex}")
    received = sum(1 for it in items if it.status in ("received", "reviewed"))
    checks = [
        {
            "key": "items",
            "ok": not outstanding,
            "label": f"All requested documents received ({len(outstanding)} outstanding)",
        },
        {
            "key": "amounts",
            "ok": not no_amounts,
            "label": f"Amounts keyed for received documents ({len(no_amounts)} missing)",
        },
        {
            "key": "rates",
            "ok": rates.verified,
            "label": "Rate table verified by a Partner for the tax year",
        },
    ]
    so = r.signoffs or {}
    for k, label in SECTIONS_INDIVIDUAL:
        checks.append(
            {
                "key": f"signoff_{k}",
                "ok": bool(so.get(k, {}).get("reviewed_by")),
                "label": f"Reviewed: {label}",
            }
        )
    return {
        "return": return_out(db, r),
        "taxpayer": {
            "id": str(tp.id),
            "name": tp.display_name,
            "filing_status": tp.filing_status,
            "state": tp.state,
        },
        "items": [item_out(it, docs) for it in items],
        "unfiled_documents": [document_out(d) for d in docs if d.item_id is None],
        "templates": list(doc_templates()),
        "inputs": {k: str(v) for k, v in sorted(inputs.items())} | {"w2_wages": str(cents(w2))},
        "k1s": k1_rows,
        "precalc": result,
        "outstanding": outstanding,
        "no_amounts": no_amounts,
        "progress": {"received": received, "total": len([i for i in items if i.status != "na"])},
        "checks": checks,
        "flags": flags,
        "rates_verified": rates.verified,
        "draft_notice": (
            "Pre-calculation for review before data entry in CCH. Not a filed return; a "
            "qualified team member reviews every number before it is entered or sent."
        ),
    }


def workpaper(db: Session, r: TaxReturn) -> dict[str, Any]:
    return business_workpaper(db, r) if r.kind == "business" else individual_workpaper(db, r)
