"""QBO connection lifecycle and the books pull. Runs inside a tenant-scoped session."""

import hashlib
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, crypto
from app.models import Account, Entity, ImportBatch, Plan, QboConnection, TbLine
from app.qbo import client
from app.qbo.client import QboAuthError
from app.qbo.tb import parse_trial_balance, suggest_category
from app.services.periods import plan_periods

TOKEN_PURPOSE = "qbo_refresh_token"


def now() -> datetime:
    return datetime.now(UTC)


def store_refresh_token(conn: QboConnection, token: str) -> None:
    conn.refresh_token_enc = crypto.encrypt(str(conn.tenant_id), TOKEN_PURPOSE, token)


def access_token(db: Session, conn: QboConnection) -> str:
    """Mint an access token. The rotated refresh token is written in the same transaction."""
    if conn.status == "disconnected" or conn.refresh_token_enc is None:
        raise QboAuthError("connection is not active")
    rt = crypto.decrypt(str(conn.tenant_id), TOKEN_PURPOSE, conn.refresh_token_enc)
    try:
        tokens = client.refresh(rt)
    except QboAuthError:
        conn.status = "needs_reauth"
        conn.last_error = "Refresh failed: reconnect QuickBooks"
        db.flush()
        raise
    store_refresh_token(conn, tokens.refresh_token)
    conn.status = "connected"
    conn.last_refresh_at = now()
    conn.last_error = ""
    db.flush()
    return tokens.access_token


def refresh_connection(db: Session, conn: QboConnection, actor: str) -> bool:
    try:
        access_token(db, conn)
        ok = True
    except QboAuthError:
        ok = False
    audit.record(
        db,
        tenant_id=conn.tenant_id,
        user_oid=actor,
        action="qbo.refresh" if ok else "qbo.refresh_failed",
        object_type="qbo_connection",
        object_id=conn.id,
        after={"realm_id": conn.realm_id, "status": conn.status},
    )
    return ok


def sync_accounts(db: Session, entity: Entity, api: client.QboApi) -> dict[str, Account]:
    """Upsert the entity's chart of accounts from QBO; returns accounts by QBO id."""
    by_source: dict[str, Account] = {
        a.source_account_id: a
        for a in db.scalars(select(Account).where(Account.entity_id == entity.id))
    }
    for qa in api.accounts():
        sid = str(qa["Id"])
        acct = by_source.get(sid)
        acct_type = str(qa.get("AccountType", ""))
        name = str(qa.get("FullyQualifiedName") or qa.get("Name", ""))
        if acct is None:
            acct = Account(
                tenant_id=entity.tenant_id, entity_id=entity.id, source_account_id=sid, name=name
            )
            db.add(acct)
            by_source[sid] = acct
        acct.name = name
        acct.acct_type = acct_type
        acct.active = bool(qa.get("Active", True))
        if acct.tax_category_code is None:
            acct.suggested_category_code = suggest_category(acct_type, name)
    db.flush()
    return by_source


def pull_books(db: Session, batch: ImportBatch, actor: str) -> None:
    entity = db.get(Entity, batch.entity_id)
    plan = db.get(Plan, batch.plan_id)
    conn = db.scalars(
        select(QboConnection).where(QboConnection.entity_id == batch.entity_id)
    ).first()
    if entity is None or plan is None:
        raise ValueError("batch references a missing plan or entity")
    if conn is None or conn.status == "disconnected":
        raise ValueError("QuickBooks is not connected for this entity")
    periods = plan_periods(plan.tax_year, entity.fye_month, plan.ytd_period_end)
    api = client.QboApi(conn.realm_id, access_token(db, conn))
    by_source = sync_accounts(db, entity, api)

    pulls = [
        (periods.py_start, periods.py_end),
        (periods.py_start, periods.py_ytd_end),
        (periods.cy_start, periods.cy_ytd_end),
    ]
    digest = hashlib.sha256()
    count = 0
    for start, end in pulls:
        for row in parse_trial_balance(api.trial_balance(start, end, plan.basis)):
            acct = by_source.get(row.source_account_id)
            if acct is None:
                acct = Account(
                    tenant_id=entity.tenant_id,
                    entity_id=entity.id,
                    source_account_id=row.source_account_id,
                    name=row.name,
                )
                db.add(acct)
                db.flush()
                by_source[row.source_account_id] = acct
            db.add(
                TbLine(
                    tenant_id=batch.tenant_id,
                    batch_id=batch.id,
                    entity_id=entity.id,
                    as_of=end,
                    account_id=acct.id,
                    debit=row.debit,
                    credit=row.credit,
                )
            )
            digest.update(f"{end}|{row.source_account_id}|{row.debit}|{row.credit}\n".encode())
            count += 1
    batch.row_count = count
    batch.hash = digest.hexdigest()
    batch.status = "pulled"
    conn.last_sync_at = now()
    audit.record(
        db,
        tenant_id=batch.tenant_id,
        user_oid=actor,
        action="import.pull",
        object_type="import_batch",
        object_id=batch.id,
        after={"realm_id": conn.realm_id, "endpoints": api.calls, "rows": count},
    )


def balance_checks(db: Session, batch: ImportBatch) -> list[dict[str, object]]:
    out = []
    for label, as_of in (
        ("PY FYE", batch.as_of_py_fye),
        ("PY YTD end", batch.as_of_py_ytd),
        ("CY YTD end", batch.as_of_cy_ytd),
    ):
        lines = db.scalars(
            select(TbLine).where(TbLine.batch_id == batch.id, TbLine.as_of == as_of)
        ).all()
        d = sum((ln.debit for ln in lines), Decimal("0"))
        c = sum((ln.credit for ln in lines), Decimal("0"))
        out.append(
            {
                "label": label,
                "as_of": as_of.isoformat(),
                "debits": str(d),
                "credits": str(c),
                "difference": str(d - c),
                "balanced": d == c,
                "lines": len(lines),
            }
        )
    return out


def unmapped_accounts(db: Session, batch: ImportBatch) -> list[Account]:
    ids = select(TbLine.account_id).where(TbLine.batch_id == batch.id).distinct()
    return list(
        db.scalars(select(Account).where(Account.id.in_(ids), Account.tax_category_code.is_(None)))
    )


def new_batch(plan: Plan, entity: Entity, actor: str, source: str = "qbo") -> ImportBatch:
    p = plan_periods(plan.tax_year, entity.fye_month, plan.ytd_period_end)
    return ImportBatch(
        id=uuid.uuid4(),
        tenant_id=plan.tenant_id,
        plan_id=plan.id,
        entity_id=entity.id,
        source=source,
        status="queued",
        as_of_py_fye=p.py_end,
        as_of_py_ytd=p.py_ytd_end,
        as_of_cy_ytd=p.cy_ytd_end,
        created_by=actor,
    )
