"""Engine test fixtures. Rates here are synthetic test values, not tax law."""

from decimal import Decimal

import pytest

from ez_engine import RateRow, RateTable


def _row(
    key: str,
    fs: str = "",
    seq: int = 1,
    threshold: str | None = None,
    rate: str | None = None,
    amount: str | None = None,
) -> RateRow:
    return RateRow(
        tax_year=2026,
        jurisdiction="federal",
        rate_key=key,
        filing_status=fs,
        seq=seq,
        threshold=Decimal(threshold) if threshold is not None else None,
        rate=Decimal(rate) if rate is not None else None,
        amount=Decimal(amount) if amount is not None else None,
        authority=f"TEST {key}",
        verified=False,
    )


@pytest.fixture
def rates() -> RateTable:
    return RateTable(
        [
            _row("ordinary_bracket", "mfj", 1, "0", "0.10"),
            _row("ordinary_bracket", "mfj", 2, "20000", "0.20"),
            _row("ordinary_bracket", "mfj", 3, "100000", "0.30"),
            _row("standard_deduction", "mfj", amount="30000"),
            _row("qbi_rate", rate="0.20"),
            _row("qbi_threshold", "mfj", amount="400000"),
            _row("meals_disallowed_pct", rate="0.50"),
            _row("entertainment_disallowed_pct", rate="1.00"),
            _row("corp_rate", rate="0.25"),
            _row("se_net_earnings_factor", rate="0.90"),
            _row("se_ss_rate", rate="0.10"),
            _row("se_medicare_rate", rate="0.02"),
            _row("ss_wage_base", amount="100000"),
            _row("se_minimum_net_earnings", amount="400"),
            _row("se_tax_deduction_pct", rate="0.50"),
            _row("standard_deduction", "single", amount="15000"),
            _row("qbi_threshold", "single", amount="200000"),
            _row("ordinary_bracket", "single", 1, "0", "0.10"),
            _row("ordinary_bracket", "single", 2, "10000", "0.20"),
        ]
    )
