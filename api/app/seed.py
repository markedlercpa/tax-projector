"""Seed firm tables (tax categories, rate table) and the synthetic sample workspace.

Run after migrations: ``python -m app.seed``. Idempotent. Synthetic data only.
"""

import csv
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import audit, rls_guard
from app.config import get_settings
from app.db import DbScope, scoped_session
from app.models import (
    Account,
    AssetClassRow,
    Entity,
    ImportBatch,
    ManualAdjustment,
    Ownership,
    Plan,
    TaxCategory,
    Taxpayer,
    TaxRate,
    TbLine,
    Tenant,
    TenantLink,
)

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
SAMPLE_TENANT = "Sample Holdings Group"
SAMPLE_ENTITY = "Sample Operating Co LLC"
SAMPLE_TAXPAYER = "Sample Owner A and Sample Owner B"
SEED_ACTOR = "seed"


def _dec(v: str) -> Decimal | None:
    return Decimal(v) if v.strip() else None


def seed_firm(db: Session) -> None:
    with (SEED_DIR / "tax_categories.csv").open() as f:
        for r in csv.DictReader(f):
            db.execute(
                insert(TaxCategory)
                .values(
                    code=r["code"],
                    name=r["name"],
                    pl_section=r["pl_section"],
                    m1_rule=r["m1_rule"],
                    sort_order=int(r["sort_order"]),
                )
                .on_conflict_do_update(
                    index_elements=["code"],
                    set_={
                        "name": r["name"],
                        "pl_section": r["pl_section"],
                        "m1_rule": r["m1_rule"],
                        "sort_order": int(r["sort_order"]),
                    },
                )
            )
    with (SEED_DIR / "asset_classes.csv").open() as f:
        for r in csv.DictReader(f):
            vals = {
                "label": r["label"],
                "recovery_years": Decimal(r["recovery_years"]),
                "method": r["method"],
                "convention": r["convention"],
                "property_type": r["property_type"],
                "bonus_eligible": r["bonus_eligible"] == "true",
                "sec179_eligible": r["sec179_eligible"] == "true",
                "sort_order": int(r["sort_order"]),
                "authority": r["authority"],
            }
            # Like the rate table: refresh the law columns, never reset a Partner's verification.
            db.execute(
                insert(AssetClassRow)
                .values(key=r["key"], verified=False, **vals)
                .on_conflict_do_update(index_elements=["key"], set_=vals)
            )
    for path in sorted(SEED_DIR.glob("tax_rates_*.csv")):
        with path.open() as f:
            for r in csv.DictReader(f):
                # Insert missing rows only: never reset a Partner's verification.
                db.execute(
                    insert(TaxRate)
                    .values(
                        tax_year=int(r["tax_year"]),
                        jurisdiction=r["jurisdiction"],
                        rate_key=r["rate_key"],
                        filing_status=r["filing_status"],
                        seq=int(r["seq"]),
                        threshold=_dec(r["threshold"]),
                        rate=_dec(r["rate"]),
                        amount=_dec(r["amount"]),
                        authority=r["authority"],
                        verified=False,
                    )
                    .on_conflict_do_nothing()
                )


# Synthetic trial balance amounts: (name, type, category, py_full, py_ytd, cy_ytd)
PL_ACCOUNTS = [
    ("Sales", "Income", "INC_GROSS_RECEIPTS", "1200000", "1080000", "1155000"),
    ("Cost of Goods Sold", "Cost of Goods Sold", "COGS", "480000", "432000", "462000"),
    ("Officer Compensation", "Expense", "EXP_OFFICER_COMP", "150000", "137500", "137500"),
    ("Salaries and Wages", "Expense", "EXP_SALARIES", "220000", "201000", "214500"),
    ("Rent", "Expense", "EXP_RENT", "60000", "55000", "57750"),
    ("Meals", "Expense", "EXP_MEALS", "12000", "11000", "11550"),
    ("Entertainment", "Expense", "EXP_ENTERTAINMENT", "4000", "3500", "2750"),
    ("Office and Other", "Expense", "EXP_OTHER", "40000", "36000", "38500"),
]
BS_FIXED = [  # name, type, category, debit-side?, amount
    ("Accounts Receivable", "Accounts Receivable", "BS_ASSET", True, "90000"),
    ("Credit Card", "Credit Card", "BS_LIABILITY", False, "15000"),
    ("Owner Distributions", "Equity", "BS_DISTRIBUTIONS", True, "100000"),
    ("Opening Balance Equity", "Equity", "BS_EQUITY", False, "50000"),
]


def seed_sample(db: Session, tid: uuid.UUID, cid: uuid.UUID) -> None:
    db.add(Tenant(id=tid, name=SAMPLE_TENANT, ignition_link="", created_by=SEED_ACTOR))
    db.add(Tenant(id=cid, name=SAMPLE_ENTITY, kind="company", created_by=SEED_ACTOR))
    db.flush()
    db.add(
        TenantLink(
            from_tenant_id=tid,
            to_tenant_id=cid,
            relation="owner",
            inherit=True,
            pct=Decimal("100"),
            created_by=SEED_ACTOR,
        )
    )
    ent = Entity(
        tenant_id=cid,
        legal_name=SAMPLE_ENTITY,
        return_form="1120-S",
        fye_month=12,
        books_source="qbo",
    )
    tp = Taxpayer(tenant_id=tid, display_name=SAMPLE_TAXPAYER, type="couple", filing_status="mfj")
    db.add_all([ent, tp])
    db.flush()
    db.add(
        Ownership(
            tenant_id=tid,
            owner_taxpayer_id=tp.id,
            owned_entity_id=ent.id,
            profit_pct=Decimal("100"),
        )
    )
    plan = Plan(tenant_id=tid, tax_year=2026, ytd_period_end=date(2026, 11, 30))
    db.add(plan)
    db.flush()
    batch = ImportBatch(
        tenant_id=tid,
        plan_id=plan.id,
        entity_id=ent.id,
        source="synthetic_seed",
        status="committed",
        as_of_py_fye=date(2025, 12, 31),
        as_of_py_ytd=date(2025, 11, 30),
        as_of_cy_ytd=date(2026, 11, 30),
        created_by=SEED_ACTOR,
        committed_at=datetime.now(UTC),
    )
    db.add(batch)
    accts: dict[str, Account] = {}
    for i, (name, typ, cat) in enumerate(
        [(a[0], a[1], a[2]) for a in PL_ACCOUNTS]
        + [(b[0], b[1], b[2]) for b in BS_FIXED]
        + [("Checking", "Bank", "BS_ASSET")]
    ):
        a = Account(
            tenant_id=cid,
            entity_id=ent.id,
            source_account_id=f"SEED-{i + 1}",
            name=name,
            acct_type=typ,
            tax_category_code=cat,
            suggested_category_code=cat,
        )
        db.add(a)
        accts[name] = a
    db.flush()
    rows = 0
    for col, as_of in ((3, batch.as_of_py_fye), (4, batch.as_of_py_ytd), (5, batch.as_of_cy_ytd)):
        debits = credits = Decimal("0")
        for acct in PL_ACCOUNTS:
            amt = Decimal(acct[col])
            is_income = acct[2].startswith("INC")
            db.add(
                TbLine(
                    tenant_id=tid,
                    batch_id=batch.id,
                    entity_id=ent.id,
                    as_of=as_of,
                    account_id=accts[acct[0]].id,
                    debit=Decimal(0) if is_income else amt,
                    credit=amt if is_income else Decimal(0),
                )
            )
            credits += amt if is_income else 0
            debits += 0 if is_income else amt
            rows += 1
        for name, _t, _c, is_debit, amount in BS_FIXED:
            amt = Decimal(amount)
            db.add(
                TbLine(
                    tenant_id=tid,
                    batch_id=batch.id,
                    entity_id=ent.id,
                    as_of=as_of,
                    account_id=accts[name].id,
                    debit=amt if is_debit else 0,
                    credit=0 if is_debit else amt,
                )
            )
            debits += amt if is_debit else 0
            credits += 0 if is_debit else amt
            rows += 1
        db.add(
            TbLine(
                tenant_id=tid,
                batch_id=batch.id,
                entity_id=ent.id,
                as_of=as_of,
                account_id=accts["Checking"].id,
                debit=credits - debits,
                credit=0,
            )
        )
        rows += 1
    batch.row_count = rows
    batch.hash = "synthetic-seed"
    db.add(
        ManualAdjustment(
            tenant_id=tid,
            plan_id=plan.id,
            target_kind="w2_wages",
            taxpayer_id=tp.id,
            amount=Decimal("150000"),
            category="Assumption",
            reason="Synthetic seed: owner W-2 wages equal to projected officer compensation",
            source_note="Synthetic seed data",
            created_by=SEED_ACTOR,
        )
    )
    audit.record(
        db,
        tenant_id=tid,
        user_oid=SEED_ACTOR,
        action="tenant.seed",
        object_type="tenant",
        object_id=tid,
        after={"name": SAMPLE_TENANT},
    )


def main() -> None:
    rls_guard.check_role(get_settings().database_url)
    with scoped_session(DbScope()) as db:
        seed_firm(db)
    with scoped_session(DbScope(all_tenants=True)) as db:
        exists = db.scalars(select(Tenant.id).where(Tenant.name == SAMPLE_TENANT)).first()
    if exists is None:
        tid, cid = uuid.uuid4(), uuid.uuid4()
        ids = (str(tid), str(cid))
        with scoped_session(DbScope(tenant_id=str(tid), read_tenants=ids, write_tenants=ids)) as db:
            seed_sample(db, tid, cid)
    print("seed complete")
    from app import client_access

    client_access.main()


if __name__ == "__main__":
    main()
