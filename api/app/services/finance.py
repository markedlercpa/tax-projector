"""Accounting and finance: monthly balances, statements, close checks, scorecard, 13-week cash
and rolling QofE. Read-only against QuickBooks; everything else lives in this database."""

import csv
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import audit
from app.models import (
    Account,
    ClosePeriod,
    CloseTask,
    Entity,
    FinBalance,
    FinMeasurable,
    FinMeasurableValue,
    FinPeriod,
    FinSettings,
    QboConnection,
    QofeAdjustment,
)
from app.qbo import client
from app.qbo.aging import parse_aging
from app.qbo.tb import parse_trial_balance, suggest_category
from app.seed import SEED_DIR
from ez_engine.finance import cashflow13, kpi, qofe
from ez_engine.finance.statements import (
    GROUPS,
    FinAccount,
    Period,
    build_periods,
    cash_flow,
    default_group,
    fiscal_start_month,
    month_end,
    months_back,
    pl_summary,
    prior_month_end,
    sum_pl,
)
from ez_engine.money import ZERO, cents

DRAFT_NOTE = (
    "Draft prepared from the client's books. A qualified team member reviews every number "
    "before it goes to the client."
)


def now() -> datetime:
    return datetime.now(UTC)


def fiscal_year_start(d: date, fye_month: int) -> date:
    m = fiscal_start_month(fye_month)
    y = d.year if d.month >= m else d.year - 1
    return date(y, m, 1)


# Settings ------------------------------------------------------------------------------------


def settings(db: Session, entity: Entity, kind: str) -> dict[str, Any]:
    row = db.scalars(
        select(FinSettings).where(FinSettings.entity_id == entity.id, FinSettings.kind == kind)
    ).first()
    return dict(row.data) if row else {}


def save_settings(
    db: Session, entity: Entity, kind: str, data: dict[str, Any], actor: str
) -> dict[str, Any]:
    row = db.scalars(
        select(FinSettings).where(FinSettings.entity_id == entity.id, FinSettings.kind == kind)
    ).first()
    if row is None:
        row = FinSettings(tenant_id=entity.tenant_id, entity_id=entity.id, kind=kind)
        db.add(row)
    row.data = data
    row.updated_at = now()
    row.updated_by = actor
    db.flush()
    return data


# Balances ------------------------------------------------------------------------------------


def accounts(db: Session, entity: Entity) -> list[Account]:
    return list(
        db.scalars(
            select(Account).where(Account.entity_id == entity.id).order_by(Account.name)
        ).all()
    )


def fin_accounts(db: Session, entity: Entity) -> list[FinAccount]:
    return [FinAccount(str(a.id), a.name, a.acct_type, a.fin_group) for a in accounts(db, entity)]


def loaded_periods(db: Session, entity: Entity) -> list[FinPeriod]:
    return list(
        db.scalars(
            select(FinPeriod).where(FinPeriod.entity_id == entity.id).order_by(FinPeriod.period_end)
        ).all()
    )


def balances(db: Session, entity: Entity) -> dict[date, dict[str, Decimal]]:
    out: dict[date, dict[str, Decimal]] = defaultdict(dict)
    for b in db.scalars(select(FinBalance).where(FinBalance.entity_id == entity.id)):
        out[b.period_end][str(b.account_id)] = b.balance
    return dict(out)


def periods(db: Session, entity: Entity) -> dict[date, Period]:
    bal = balances(db, entity)
    return build_periods(fin_accounts(db, entity), bal, list(bal), entity.fye_month)


def store_period(
    db: Session,
    entity: Entity,
    period_end: date,
    rows: list[tuple[Account, Decimal]],
    source: str,
    actor: str,
) -> FinPeriod:
    """Replace the balances for one month end."""
    db.execute(
        delete(FinBalance).where(
            FinBalance.entity_id == entity.id, FinBalance.period_end == period_end
        )
    )
    merged: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for acct, bal in rows:
        merged[acct.id] += bal
    for aid, bal in merged.items():
        db.add(
            FinBalance(
                tenant_id=entity.tenant_id,
                entity_id=entity.id,
                period_end=period_end,
                account_id=aid,
                balance=cents(bal),
            )
        )
    p = db.scalars(
        select(FinPeriod).where(
            FinPeriod.entity_id == entity.id, FinPeriod.period_end == period_end
        )
    ).first()
    if p is None:
        p = FinPeriod(tenant_id=entity.tenant_id, entity_id=entity.id, period_end=period_end)
        db.add(p)
    p.source = source
    p.row_count = len(merged)
    p.loaded_at = now()
    p.loaded_by = actor
    db.flush()
    return p


def pull_qbo(
    db: Session, entity: Entity, through: date, months: int, basis: str, actor: str
) -> dict[str, Any]:
    """Month-end trial balances (fiscal year to date) and the A/R and A/P aging detail."""
    from app.services import qbo as qbo_service

    conn = db.scalars(select(QboConnection).where(QboConnection.entity_id == entity.id)).first()
    if conn is None or conn.status == "disconnected":
        raise ValueError("QuickBooks is not connected for this entity")
    api = client.QboApi(conn.realm_id, qbo_service.access_token(db, conn))
    by_source = qbo_service.sync_accounts(db, entity, api)
    loaded = []
    for d in months_back(through, months):
        start = fiscal_year_start(d, entity.fye_month)
        report = api.trial_balance(start, d, basis)
        rows: list[tuple[Account, Decimal]] = []
        for r in parse_trial_balance(report):
            acct = by_source.get(r.source_account_id)
            if acct is None:
                acct = Account(
                    tenant_id=entity.tenant_id,
                    entity_id=entity.id,
                    source_account_id=r.source_account_id,
                    name=r.name,
                )
                db.add(acct)
                db.flush()
                by_source[r.source_account_id] = acct
            rows.append((acct, r.debit - r.credit))
        store_period(db, entity, d, rows, "qbo", actor)
        loaded.append(d.isoformat())
    aging: dict[str, Any] = {"as_of": through.isoformat(), "source": "qbo"}
    for key, name in (("ar", "AgedReceivableDetail"), ("ap", "AgedPayableDetail")):
        rep = api.report(name, {"report_date": through.isoformat()})
        aging[key] = parse_aging(rep)
    prior = settings(db, entity, "cash13_sources")
    aging["billings"] = prior.get("billings", [])
    save_settings(db, entity, "cash13_sources", aging, actor)
    b = settings(db, entity, "books")
    b.update({"basis": basis, "last_pull": {"at": now().isoformat(), "status": "ok", "error": ""}})
    save_settings(db, entity, "books", b, actor)
    conn.last_sync_at = now()
    audit.record(
        db,
        tenant_id=entity.tenant_id,
        user_oid=actor,
        action="finance.pull",
        object_type="entity",
        object_id=entity.id,
        after={"months": loaded, "endpoints": api.calls},
    )
    return {"months": loaded}


ACCOUNT_TYPES = (
    "Bank",
    "Accounts Receivable",
    "Other Current Asset",
    "Fixed Asset",
    "Other Asset",
    "Accounts Payable",
    "Credit Card",
    "Other Current Liability",
    "Long Term Liability",
    "Equity",
    "Income",
    "Cost of Goods Sold",
    "Expense",
    "Other Income",
    "Other Expense",
)


def import_period(
    db: Session,
    entity: Entity,
    period_end: date,
    rows: list[dict[str, Any]],
    source: str,
    actor: str,
) -> tuple[FinPeriod, list[str]]:
    """Rows: {account, acct_type, debit, credit}. Returns the period and any errors (all or
    nothing: nothing is stored when there is an error)."""
    errors: list[str] = []
    existing = {a.name.strip().lower(): a for a in accounts(db, entity)}
    staged: list[tuple[str, str, Decimal]] = []
    for i, r in enumerate(rows, start=1):
        name = str(r.get("account", "")).strip()
        typ = str(r.get("acct_type", "")).strip()
        if not name:
            errors.append(f"Row {i}: account name is required")
            continue
        acct = existing.get(name.lower())
        if acct is None and typ not in ACCOUNT_TYPES:
            errors.append(f"Row {i} ({name}): account type must be one of the QuickBooks types")
            continue
        try:
            dr = Decimal(str(r.get("debit") or "0").replace(",", ""))
            cr = Decimal(str(r.get("credit") or "0").replace(",", ""))
        except ArithmeticError:
            errors.append(f"Row {i} ({name}): debit and credit must be numbers")
            continue
        staged.append((name, typ, dr - cr))
    total = sum((b for _, _, b in staged), ZERO)
    if not errors and abs(total) >= Decimal("0.01"):
        errors.append(f"The trial balance does not balance: debits less credits = {cents(total)}")
    if errors:
        return FinPeriod(period_end=period_end), errors
    out: list[tuple[Account, Decimal]] = []
    for name, typ, bal in staged:
        acct = existing.get(name.lower())
        if acct is None:
            acct = Account(
                tenant_id=entity.tenant_id,
                entity_id=entity.id,
                source_account_id=f"manual:{name.lower()}",
                name=name,
                acct_type=typ,
                suggested_category_code=suggest_category(typ, name),
            )
            db.add(acct)
            db.flush()
            existing[name.lower()] = acct
        elif typ and typ in ACCOUNT_TYPES and acct.source_account_id.startswith("manual:"):
            acct.acct_type = typ
        out.append((acct, bal))
    return store_period(db, entity, period_end, out, source, actor), []


def parse_tb_csv(text: str) -> list[dict[str, str]]:
    """CSV with columns account, type (or acct_type), debit, credit (or balance)."""
    reader = csv.DictReader(text.strip().splitlines())
    out = []
    for raw in reader:
        r = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw.items()}
        row = {
            "account": r.get("account") or r.get("name", ""),
            "acct_type": r.get("acct_type") or r.get("type", ""),
            "debit": r.get("debit", ""),
            "credit": r.get("credit", ""),
        }
        if "balance" in r and not row["debit"] and not row["credit"]:
            row["debit"] = r["balance"]
        out.append(row)
    return out


# Statements ----------------------------------------------------------------------------------


def account_rows(db: Session, entity: Entity) -> list[dict[str, Any]]:
    return [
        {
            "id": str(a.id),
            "name": a.name,
            "acct_type": a.acct_type,
            "fin_group": a.fin_group,
            "default_group": default_group(a.acct_type, a.name),
            "group": a.fin_group or default_group(a.acct_type, a.name),
        }
        for a in accounts(db, entity)
    ]


def statements(db: Session, entity: Entity, end: date | None, months: int) -> dict[str, Any]:
    ps = periods(db, entity)
    if not ps:
        return {"periods": [], "cash_flows": [], "flags": ["No months loaded yet."]}
    end = end or max(ps)
    ends = [d for d in months_back(end, months) if d in ps]
    cfs = []
    for d in ends:
        prev = ps.get(prior_month_end(d))
        if prev is not None:
            cfs.append(cash_flow(ps[d], prev).as_dict())
    flags = sorted({f for d in ends for f in ps[d].flags})
    return {
        "groups": {k: {"label": v[0], "statement": v[1]} for k, v in GROUPS.items()},
        "periods": [ps[d].as_dict() for d in ends],
        "cash_flows": cfs,
        "flags": flags,
    }


# Close ---------------------------------------------------------------------------------------


def default_checklist() -> list[dict[str, Any]]:
    with (SEED_DIR / "close_checklist.csv").open() as f:
        return [
            {
                "section": r["section"],
                "title": r["title"],
                "description": r["description"],
                "due_day": int(r["due_day"]),
                "check_key": r["check_key"],
            }
            for r in csv.DictReader(f)
        ]


def business_day(period_end: date, n: int) -> date:
    """The nth business day after the month end (weekends skipped; holidays not modeled)."""
    d = period_end
    left = n
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


def create_close(db: Session, entity: Entity, period_end: date, actor: str) -> ClosePeriod:
    """New close for a month. Tasks roll forward from the latest earlier close, or the firm
    default checklist for the first one."""
    prior = db.scalars(
        select(ClosePeriod)
        .where(ClosePeriod.entity_id == entity.id, ClosePeriod.period_end < period_end)
        .order_by(ClosePeriod.period_end.desc())
    ).first()
    c = ClosePeriod(
        tenant_id=entity.tenant_id, entity_id=entity.id, period_end=period_end, created_by=actor
    )
    db.add(c)
    db.flush()
    src: list[dict[str, Any]]
    if prior is not None:
        src = [
            {
                "section": t.section,
                "title": t.title,
                "description": t.description,
                "due_day": t.due_day,
                "check_key": t.check_key,
                "assignee": t.assignee,
                "reviewer": t.reviewer,
            }
            for t in close_tasks(db, prior)
        ]
    else:
        src = default_checklist()
    for i, t in enumerate(src):
        db.add(
            CloseTask(
                tenant_id=entity.tenant_id,
                close_id=c.id,
                position=i,
                section=t["section"],
                title=t["title"],
                description=t.get("description", ""),
                due_day=int(t.get("due_day", 5)),
                check_key=t.get("check_key", ""),
                assignee=t.get("assignee", ""),
                reviewer=t.get("reviewer", ""),
            )
        )
    db.flush()
    return c


def close_tasks(db: Session, c: ClosePeriod) -> list[CloseTask]:
    return list(
        db.scalars(
            select(CloseTask)
            .where(CloseTask.close_id == c.id)
            .order_by(CloseTask.position, CloseTask.title)
        ).all()
    )


UNCATEGORIZED = ("uncategorized", "ask my accountant", "suspense", "opening balance equity")


def run_checks(db: Session, entity: Entity, period_end: date) -> dict[str, dict[str, str]]:
    """Automated close checks. status: pass | fail | na (no data)."""
    ps = periods(db, entity)
    bal = balances(db, entity).get(period_end)
    out: dict[str, dict[str, str]] = {}
    na = {"status": "na", "detail": f"No balances loaded for {period_end.isoformat()}"}
    if bal is None:
        return {
            k: dict(na)
            for k in (
                "bs_balanced",
                "undeposited",
                "negative_cash",
                "uncategorized",
                "ar_ties",
                "ap_ties",
            )
        }
    accts = {a.id: a for a in fin_accounts(db, entity)}
    p = ps.get(period_end)
    if p is None:
        out["bs_balanced"] = {
            "status": "na",
            "detail": "The prior month is needed to build this month's statements",
        }
    else:
        oob = p.out_of_balance
        ok = abs(oob) < Decimal("1")
        out["bs_balanced"] = {
            "status": "pass" if ok else "fail",
            "detail": "Balances" if ok else f"Out of balance by {oob}",
        }
    und = [
        (a.name, v)
        for k, v in bal.items()
        if (a := accts.get(k)) and "undeposited" in a.name.lower()
    ]
    und_total = sum((v for _, v in und), ZERO)
    out["undeposited"] = {
        "status": "pass" if und_total == ZERO else "fail",
        "detail": "Zero" if und_total == ZERO else f"Undeposited funds of {und_total}",
    }
    neg = [
        a.name for k, v in bal.items() if (a := accts.get(k)) and a.acct_type == "Bank" and v < ZERO
    ]
    out["negative_cash"] = {
        "status": "fail" if neg else "pass",
        "detail": ("Negative: " + ", ".join(neg)) if neg else "No negative bank balances",
    }
    unc = [
        f"{a.name} ({v})"
        for k, v in bal.items()
        if (a := accts.get(k)) and v != ZERO and any(w in a.name.lower() for w in UNCATEGORIZED)
    ]
    out["uncategorized"] = {
        "status": "fail" if unc else "pass",
        "detail": ("Open: " + ", ".join(unc[:6])) if unc else "None open",
    }
    src = settings(db, entity, "cash13_sources")
    for key, grp, label in (("ar_ties", "ar", "A/R"), ("ap_ties", "ap", "A/P")):
        if src.get("as_of") != period_end.isoformat() or not isinstance(src.get(grp), list):
            out[key] = {
                "status": "na",
                "detail": f"Load the {label} aging as of {period_end.isoformat()} to tie it out",
            }
            continue
        aging = sum((Decimal(str(i.get("amount", "0"))) for i in src[grp]), ZERO)
        book = p.bs[grp] if p is not None else ZERO
        diff = cents(aging - book)
        out[key] = {
            "status": "pass" if abs(diff) < Decimal("1") else "fail",
            "detail": f"Aging {cents(aging)} vs balance sheet {book}"
            + ("" if abs(diff) < Decimal("1") else f"; difference {diff}. Do not plug."),
        }
    return out


# Scorecard -----------------------------------------------------------------------------------


def week_ends(as_of: date, n: int) -> list[date]:
    """n weeks ending Friday, the last on or before as_of."""
    last = as_of - timedelta(days=(as_of.weekday() - 4) % 7)
    return [last - timedelta(days=7 * k) for k in range(n - 1, -1, -1)]


def scorecard(
    db: Session, tenant_id: uuid.UUID, entity: Entity | None, grain: str, as_of: date, n: int
) -> dict[str, Any]:
    q = select(FinMeasurable).where(
        FinMeasurable.tenant_id == tenant_id, FinMeasurable.grain == grain
    )
    if entity is not None:
        q = q.where((FinMeasurable.entity_id == entity.id) | (FinMeasurable.entity_id.is_(None)))
    ms = list(db.scalars(q.order_by(FinMeasurable.position, FinMeasurable.title)).all())
    if grain == "weekly":
        cols = week_ends(as_of, n)
    else:
        last = as_of if as_of == month_end(as_of.year, as_of.month) else prior_month_end(as_of)
        cols = months_back(last, n)
    cache: dict[uuid.UUID, dict[date, Period]] = {}
    rows = []
    for m in ms:
        vals: dict[date, Decimal | None] = {}
        if m.source == "manual":
            for v in db.scalars(
                select(FinMeasurableValue).where(
                    FinMeasurableValue.measurable_id == m.id,
                    FinMeasurableValue.period_end.in_(cols),
                )
            ):
                vals[v.period_end] = v.value
        elif m.entity_id is not None:
            if m.entity_id not in cache:
                e = db.get(Entity, m.entity_id)
                cache[m.entity_id] = periods(db, e) if e is not None else {}
            ps = cache[m.entity_id]
            for d in cols:
                key = d if grain == "monthly" else _last_closed_month(d, ps)
                vals[d] = kpi.compute(m.metric_key, ps, key) if key else None
        cells = [
            {
                "period_end": d.isoformat(),
                "value": None if vals.get(d) is None else str(vals[d]),
                "status": kpi.status(vals.get(d), m.goal, m.op),
            }
            for d in cols
        ]
        on = sum(1 for c in cells if c["status"] == "on")
        scored = sum(1 for c in cells if c["status"] != "none")
        rows.append(
            {
                "id": str(m.id),
                "entity_id": str(m.entity_id) if m.entity_id else None,
                "title": m.title,
                "owner": m.owner,
                "source": m.source,
                "metric_key": m.metric_key,
                "unit": m.unit,
                "goal": None if m.goal is None else str(m.goal.normalize()),
                "op": m.op,
                "grain": m.grain,
                "position": m.position,
                "active": m.active,
                "cells": cells,
                "on_track_pct": None if not scored else round(on * 100 / scored),
            }
        )
    return {"grain": grain, "columns": [d.isoformat() for d in cols], "rows": rows}


def _last_closed_month(d: date, ps: dict[date, Period]) -> date | None:
    """For a weekly column, the latest loaded month end on or before the week end."""
    cands = [p for p in ps if p <= d]
    return max(cands) if cands else None


def metric_catalog() -> list[dict[str, Any]]:
    return [
        {
            "key": m.key,
            "label": m.label,
            "unit": m.unit,
            "direction": m.direction,
            "definition": m.definition,
        }
        for m, _ in kpi.METRICS.values()
    ]


# 13-week cash ----------------------------------------------------------------------------------


def default_cash_model(db: Session, entity: Entity, as_of: date) -> dict[str, Any]:
    ps = periods(db, entity)
    beg = ZERO
    if ps:
        last = max(ps)
        beg = ps[last].bs["cash"]
    return {
        "settings": {
            "as_of": as_of.isoformat(),
            "beg_cash": str(beg),
            "min_cash": "0",
            "loc_balance": "0",
            "loc_limit": "0",
        },
        "rules": cashflow13.DEFAULT_RULES,
        "lines": [],
        "overrides": [],
        "not_in_forecast": [],
    }


def cash13(db: Session, entity: Entity, today: date) -> dict[str, Any]:
    model = settings(db, entity, "cash13") or default_cash_model(db, entity, today)
    src = settings(db, entity, "cash13_sources")
    sources = {
        "ar": src.get("ar", []) or [],
        "ap": src.get("ap", []) or [],
        "billings": src.get("billings", []) or [],
    }
    try:
        forecast: dict[str, Any] | None = cashflow13.build(model, sources).as_dict()
        error = ""
    except (ValueError, KeyError, TypeError, ArithmeticError) as e:
        forecast, error = None, f"The model could not run: {type(e).__name__}: {e}"[:300]
    return {
        "model": model,
        "sources": {
            "as_of": src.get("as_of"),
            "source": src.get("source", ""),
            "counts": {k: len(v) for k, v in sources.items()},
            "totals": {
                k: str(sum((Decimal(str(i.get("amount", "0"))) for i in v), ZERO))
                for k, v in sources.items()
            },
            "items": sources,
        },
        "forecast": forecast,
        "error": error,
        "note": DRAFT_NOTE,
    }


# QofE ----------------------------------------------------------------------------------------


def adjustments(db: Session, entity: Entity) -> list[QofeAdjustment]:
    return list(
        db.scalars(
            select(QofeAdjustment)
            .where(QofeAdjustment.entity_id == entity.id)
            .order_by(QofeAdjustment.period_end, QofeAdjustment.created_at)
        ).all()
    )


def qofe_view(
    db: Session,
    entity: Entity,
    as_of: date | None,
    extra: list[Any] | None = None,
    val_in: dict[str, Any] | None = None,
    dscr_in: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rolling QofE for a company. A deal passes its own diligence adjustments (``extra``) and
    its own valuation and DSCR inputs on top of the company's books and adjustments."""
    ps = periods(db, entity)
    adj = [*adjustments(db, entity), *(extra or [])]
    val_in = settings(db, entity, "valuation") if val_in is None else val_in
    dscr_in = settings(db, entity, "dscr") if dscr_in is None else dscr_in
    base = {
        "adjustments": [
            {
                "id": str(a.id),
                "period_end": a.period_end.isoformat(),
                "category": a.category,
                "label": a.label,
                "amount": str(a.amount),
                "support": a.support,
            }
            for a in adj
        ],
        "categories": qofe.CATEGORIES,
        "valuation_inputs": val_in,
        "dscr_inputs": dscr_in,
        "note": DRAFT_NOTE,
    }
    if not ps:
        return {**base, "result": None, "valuation": None, "dscr": None}
    as_of = as_of if as_of in ps else max(ps)
    r = qofe.rolling_qofe(
        ps,
        [qofe.Adjustment(str(a.id), a.period_end, a.category, a.label, a.amount) for a in adj],
        as_of,
    )
    basis_choice = str(val_in.get("ebitda_basis", "ttm_adjusted"))
    ebitda = r.ttm_adjusted if basis_choice == "ttm_adjusted" else r.ttm_reported
    if ebitda is None:
        # Fewer than 12 months: annualize what is loaded.
        rows = r.months[-12:]
        if rows:
            tot = sum(
                (
                    m.adjusted_ebitda if basis_choice == "ttm_adjusted" else m.reported_ebitda
                    for m in rows
                ),
                ZERO,
            )
            ebitda = cents(tot * 12 / len(rows))
            r.flags.append(f"EBITDA basis annualized from {len(rows)} months.")
        else:
            ebitda = ZERO
    p = ps[as_of]
    v_in = {
        "debt": str(p.debt),
        "cash": str(p.bs["cash"]),
        "nwc_actual": None if r.nwc_actual is None else str(r.nwc_actual),
        "nwc_peg": None if r.nwc_peg is None else str(r.nwc_peg),
        **{k: v for k, v in val_in.items() if v not in (None, "")},
    }
    for k, dflt in (("multiple_low", "3"), ("multiple_base", "4"), ("multiple_high", "5")):
        v_in.setdefault(k, dflt)
    d_in = {"loan_years": "10", "threshold": "1.25", **dscr_in}
    if "existing_debt_service" not in dscr_in:
        ttm = r.months[-12:]
        interest = sum((ps[m.period_end].pl["interest"] for m in ttm), ZERO)
        d_in["existing_debt_service"] = str(interest)
    return {
        **base,
        "as_of": as_of.isoformat(),
        "result": r.as_dict(),
        "ebitda_basis": str(ebitda),
        "valuation": qofe.valuation(ebitda, v_in),
        "dscr": qofe.dscr(ebitda, d_in),
    }


# Reports -------------------------------------------------------------------------------------


def _quarter_months(q_end: date) -> list[date]:
    return months_back(q_end, 3)


def _pl_block(ps: dict[date, Period], ends: list[date]) -> dict[str, str] | None:
    if not ends or not all(e in ps for e in ends):
        return None
    return {k: str(cents(v)) for k, v in pl_summary(sum_pl([ps[e] for e in ends])).items()}


def month_end_report(db: Session, entity: Entity, period_end: date) -> dict[str, Any]:
    ps = periods(db, entity)
    if period_end not in ps:
        raise LookupError(f"No statements for {period_end.isoformat()}")
    p = ps[period_end]
    prev = ps.get(prior_month_end(period_end))
    py = ps.get(months_back(period_end, 13)[0])
    fy_start = fiscal_year_start(period_end, entity.fye_month)
    ytd = [d for d in ps if fy_start <= d <= period_end]
    py_ytd = [months_back(d, 13)[0] for d in ytd]
    trend = [d for d in months_back(period_end, 12) if d in ps]
    kpis = []
    for key in (
        "revenue",
        "gross_margin",
        "ebitda",
        "ebitda_margin",
        "net_income",
        "cash",
        "working_capital",
        "current_ratio",
        "dso",
        "dpo",
        "runway",
    ):
        m = kpi.METRICS[key][0]
        cur = kpi.compute(key, ps, period_end)
        pri = kpi.compute(key, ps, prior_month_end(period_end))
        kpis.append(
            {
                "key": key,
                "label": m.label,
                "unit": m.unit,
                "value": None if cur is None else str(cur),
                "prior": None if pri is None else str(pri),
            }
        )
    commentary = settings(db, entity, "books").get("commentary", {}).get(period_end.isoformat(), "")
    return {
        "entity": entity.legal_name,
        "period_end": period_end.isoformat(),
        "month": p.as_dict(),
        "prior_month": prev.as_dict() if prev else None,
        "prior_year_month": py.as_dict() if py else None,
        "ytd": _pl_block(ps, sorted(ytd)),
        "prior_ytd": _pl_block(ps, sorted(py_ytd)),
        "ytd_months": len(ytd),
        "cash_flow": cash_flow(p, prev).as_dict() if prev else None,
        "trend": [
            {"period_end": d.isoformat(), **{k: v for k, v in ps[d].summary().items()}}
            for d in trend
        ],
        "kpis": kpis,
        "checks": run_checks(db, entity, period_end),
        "commentary": commentary,
        "groups": {k: v[0] for k, v in GROUPS.items()},
        "flags": p.flags,
        "note": DRAFT_NOTE,
    }


def quarter_end_for(d: date, fye_month: int) -> date:
    """Fiscal quarter end on or after d."""
    start = fiscal_start_month(fye_month)
    for k in range(12):
        y, m = (d.year, d.month + k) if d.month + k <= 12 else (d.year + 1, d.month + k - 12)
        if (m - start) % 3 == 2:
            return month_end(y, m)
    return month_end(d.year, d.month)


def board_pack(db: Session, entity: Entity, quarter_end: date, today: date) -> dict[str, Any]:
    ps = periods(db, entity)
    if quarter_end not in ps:
        raise LookupError(f"No statements for {quarter_end.isoformat()}")
    q = _quarter_months(quarter_end)
    prior_q = months_back(prior_month_end(q[0]), 3)
    py_q = [months_back(d, 13)[0] for d in q]
    fy_start = fiscal_year_start(quarter_end, entity.fye_month)
    ytd = sorted(d for d in ps if fy_start <= d <= quarter_end)
    quarters = []
    end = quarter_end
    for _ in range(5):
        months = _quarter_months(end)
        blk = _pl_block(ps, months)
        if blk is not None:
            quarters.append({"quarter_end": end.isoformat(), **blk})
        end = prior_month_end(months[0])
    quarters.reverse()
    p = ps[quarter_end]
    beg = ps.get(prior_month_end(q[0]))
    cf_months = [
        cash_flow(ps[d], ps[prior_month_end(d)]) for d in q if d in ps and prior_month_end(d) in ps
    ]
    cf_total: dict[str, str] | None = None
    if len(cf_months) == 3:
        keys = ("operating", "investing", "financing_debt", "financing_equity", "net_change")
        cf_total = {k: str(sum((getattr(c, k) for c in cf_months), ZERO)) for k in keys}
        cf_total["beginning_cash"] = str(cf_months[0].beginning_cash)
        cf_total["ending_cash"] = str(cf_months[-1].ending_cash)
    sc = scorecard(db, entity.tenant_id, entity, "monthly", quarter_end, 3)
    qv = qofe_view(db, entity, quarter_end)
    cash = cash13(db, entity, today)
    fc = cash.get("forecast") or {}
    closes = db.scalars(
        select(ClosePeriod).where(ClosePeriod.entity_id == entity.id, ClosePeriod.period_end.in_(q))
    ).all()
    commentary = (
        settings(db, entity, "books").get("commentary", {}).get(quarter_end.isoformat(), "")
    )
    return {
        "entity": entity.legal_name,
        "quarter_end": quarter_end.isoformat(),
        "quarter": _pl_block(ps, q),
        "prior_quarter": _pl_block(ps, prior_q),
        "prior_year_quarter": _pl_block(ps, py_q),
        "ytd": _pl_block(ps, ytd),
        "quarters": quarters,
        "balance_sheet": p.as_dict(),
        "beginning_balance_sheet": beg.as_dict() if beg else None,
        "cash_flow": cf_total,
        "scorecard": sc,
        "qofe": {
            "ttm_revenue": (qv.get("result") or {}).get("ttm_revenue"),
            "ttm_reported_ebitda": (qv.get("result") or {}).get("ttm_reported_ebitda"),
            "ttm_adjusted_ebitda": (qv.get("result") or {}).get("ttm_adjusted_ebitda"),
            "valuation": qv.get("valuation"),
            "dscr": qv.get("dscr"),
        },
        "cash_outlook": fc.get("summary"),
        "close": [{"period_end": c.period_end.isoformat(), "status": c.status} for c in closes],
        "commentary": commentary,
        "groups": {k: v[0] for k, v in GROUPS.items()},
        "note": DRAFT_NOTE,
    }
