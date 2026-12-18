"""Load the firm rate table for the engine."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TaxRate
from ez_engine import RateRow, RateTable


def load_rate_table(db: Session, tax_year: int, all_years: bool = False) -> RateTable:
    """Rows for one tax year, or every year on file (fixed assets placed in service in earlier
    years and the multi-year projector need the other years)."""
    q = select(TaxRate)
    if not all_years:
        q = q.where(TaxRate.tax_year == tax_year)
    rows = db.scalars(q).all()
    return RateTable(
        [
            RateRow(
                tax_year=r.tax_year,
                jurisdiction=r.jurisdiction,
                rate_key=r.rate_key,
                filing_status=r.filing_status,
                seq=r.seq,
                threshold=r.threshold,
                rate=r.rate,
                amount=r.amount,
                authority=r.authority,
                verified=r.verified,
            )
            for r in rows
        ]
    )


def rates_verified(db: Session, tax_year: int) -> bool:
    rows = db.scalars(select(TaxRate.verified).where(TaxRate.tax_year == tax_year)).all()
    return bool(rows) and all(rows)
