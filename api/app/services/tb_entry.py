"""Trial balances for entities without QuickBooks: a file import or manual entry.

Both arrive as the same rows: one per account, with a debit and credit for the prior year
end, the prior-year YTD end and the current YTD end. They become an import batch in the
"pulled" state, so the same balance checks, mapping and commit apply as for a QBO pull.
Accounts are keyed by name, so mappings carry over from one upload to the next.
"""

import hashlib
import re
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Entity, ImportBatch, Plan, TbLine
from app.qbo.tb import TYPE_SUGGESTIONS, suggest_category
from app.schemas import TbEntry
from app.services.qbo import new_batch

ACCOUNT_TYPES = tuple(TYPE_SUGGESTIONS)
_TYPES_BY_KEY = {t.casefold(): t for t in ACCOUNT_TYPES}


def account_key(name: str) -> str:
    return "name:" + re.sub(r"\s+", " ", name.strip()).casefold()


def _account_type(raw: str, account: str) -> str:
    if not raw.strip():
        return ""
    t = _TYPES_BY_KEY.get(raw.strip().casefold())
    if t is None:
        raise HTTPException(
            422,
            f'Account "{account}": type "{raw.strip()}" is not recognized. '
            f"Use one of: {', '.join(ACCOUNT_TYPES)}, or leave it blank.",
        )
    return t


def enter_tb(db: Session, plan: Plan, entity: Entity, body: TbEntry, actor: str) -> ImportBatch:
    seen: dict[str, str] = {}
    for r in body.rows:
        k = account_key(r.account)
        if k in seen:
            raise HTTPException(422, f'Account "{r.account.strip()}" appears more than once.')
        seen[k] = r.account
    types = {account_key(r.account): _account_type(r.acct_type, r.account) for r in body.rows}

    batch = new_batch(plan, entity, actor, source=body.source)
    db.add(batch)
    db.flush()

    by_key = {
        a.source_account_id: a
        for a in db.scalars(select(Account).where(Account.entity_id == entity.id))
    }
    digest = hashlib.sha256()
    count = 0
    for r in body.rows:
        key = account_key(r.account)
        name = re.sub(r"\s+", " ", r.account.strip())
        acct = by_key.get(key)
        if acct is None:
            acct = Account(
                tenant_id=entity.tenant_id, entity_id=entity.id, source_account_id=key, name=name
            )
            db.add(acct)
            by_key[key] = acct
        acct.name = name
        if types[key]:
            acct.acct_type = types[key]
        acct.active = True
        if acct.tax_category_code is None:
            acct.suggested_category_code = suggest_category(acct.acct_type, name)
        db.flush()
        for as_of, amt in (
            (batch.as_of_py_fye, r.py_fye),
            (batch.as_of_py_ytd, r.py_ytd),
            (batch.as_of_cy_ytd, r.cy_ytd),
        ):
            debit, credit = Decimal(amt.debit), Decimal(amt.credit)
            if debit == 0 and credit == 0:
                continue
            db.add(
                TbLine(
                    tenant_id=plan.tenant_id,
                    batch_id=batch.id,
                    entity_id=entity.id,
                    as_of=as_of,
                    account_id=acct.id,
                    debit=debit,
                    credit=credit,
                )
            )
            digest.update(f"{as_of}|{key}|{debit}|{credit}\n".encode())
            count += 1
    if count == 0:
        raise HTTPException(422, "Enter at least one amount.")
    batch.row_count = count
    batch.hash = digest.hexdigest()
    batch.status = "pulled"
    return batch
