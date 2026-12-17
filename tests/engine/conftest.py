"""Engine test fixtures. Rates here are synthetic round numbers for hand-checkable tests; they
are not tax law."""

from decimal import Decimal

import pytest

from ez_engine import PLLine, RateRow, RateTable


def _row(
    key: str,
    fs: str = "",
    seq: int = 1,
    threshold: str | None = None,
    rate: str | None = None,
    amount: str | None = None,
    j: str = "federal",
) -> RateRow:
    return RateRow(
        tax_year=2026,
        jurisdiction=j,
        rate_key=key,
        filing_status=fs,
        seq=seq,
        threshold=Decimal(threshold) if threshold is not None else None,
        rate=Decimal(rate) if rate is not None else None,
        amount=Decimal(amount) if amount is not None else None,
        authority=f"TEST {j} {key}",
        verified=False,
    )


def _amt(key: str, value: str, fs: str = "", j: str = "federal") -> RateRow:
    return _row(key, fs, amount=value, j=j)


def _rate(key: str, value: str, fs: str = "", j: str = "federal") -> RateRow:
    return _row(key, fs, rate=value, j=j)


def _brackets(key: str, fs: str, pairs: list[tuple[str, str]], j: str = "federal") -> list[RateRow]:
    return [_row(key, fs, n, t, r, j=j) for n, (t, r) in enumerate(pairs, start=1)]


ROWS: list[RateRow] = [
    *_brackets("ordinary_bracket", "mfj", [("0", "0.10"), ("20000", "0.20"), ("100000", "0.30")]),
    *_brackets("ordinary_bracket", "single", [("0", "0.10"), ("10000", "0.20"), ("50000", "0.30")]),
    _amt("standard_deduction", "30000", "mfj"),
    _amt("standard_deduction", "15000", "single"),
    *_brackets("cg_bracket", "", [("0", "0.00"), ("50000", "0.15"), ("500000", "0.20")]),
    _rate("qbi_rate", "0.20"),
    _amt("qbi_threshold", "400000", "mfj"),
    _amt("qbi_threshold", "200000", "single"),
    _amt("qbi_phase_in_end", "500000", "mfj"),
    _amt("qbi_phase_in_end", "250000", "single"),
    _rate("qbi_w2_pct", "0.50"),
    _rate("qbi_w2_alt_pct", "0.25"),
    _rate("qbi_ubia_pct", "0.025"),
    _amt("qbi_min_deduction", "400"),
    _amt("qbi_min_qbi", "1000"),
    _rate("meals_disallowed_pct", "0.50"),
    _rate("entertainment_disallowed_pct", "1.00"),
    _rate("corp_rate", "0.25"),
    _rate("se_net_earnings_factor", "0.90"),
    _rate("se_ss_rate", "0.10"),
    _rate("se_medicare_rate", "0.02"),
    _amt("ss_wage_base", "100000"),
    _amt("se_minimum_net_earnings", "400"),
    _rate("se_tax_deduction_pct", "0.50"),
    _amt("deferral_limit", "20000"),
    _amt("catch_up_limit", "5000"),
    _amt("dc_annual_limit", "60000"),
    _amt("comp_limit", "300000"),
    _rate("employer_contrib_pct", "0.25"),
    _amt("hsa_limit_self", "4000"),
    _amt("hsa_limit_family", "8000"),
    _amt("ebl_threshold", "500000"),
    _rate("addl_medicare_rate", "0.01"),
    _amt("addl_medicare_threshold", "250000"),
    _rate("niit_rate", "0.04"),
    _amt("niit_threshold", "250000"),
    _amt("capital_loss_limit", "3000"),
    _rate("charitable_floor_pct", "0.005"),
    _rate("charitable_cash_limit_pct", "0.60"),
    _amt("charitable_nonitemizer", "2000"),
    _rate("medical_floor_pct", "0.075"),
    _amt("salt_cap", "40000"),
    _amt("salt_phaseout_threshold", "500000"),
    _rate("salt_phaseout_rate", "0.30"),
    _amt("salt_floor", "10000"),
    _amt("sec68_numerator", "2"),
    _amt("sec68_denominator", "37"),
    _amt("amt_exemption", "100000"),
    _amt("amt_phaseout_threshold", "1000000"),
    _rate("amt_phaseout_rate", "0.50"),
    *_brackets("amt_bracket", "", [("0", "0.26"), ("200000", "0.28")]),
    _amt("ctc_amount", "2000"),
    _amt("ctc_refundable_max", "1500"),
    _amt("ctc_phaseout_threshold", "400000"),
    _amt("ctc_phaseout_step", "1000"),
    _amt("ctc_phaseout_per_step", "50"),
    _amt("actc_earned_floor", "2500"),
    _rate("actc_rate", "0.15"),
    _rate("est_current_pct", "0.90"),
    _rate("est_prior_pct", "1.00"),
    _rate("est_prior_pct_high", "1.10"),
    _amt("est_high_agi_threshold", "150000"),
    _amt("est_minimum_balance", "1000"),
    _rate("corp_charitable_limit_pct", "0.10"),
    _rate("nol_limit_pct", "0.80"),
    _amt("sec179_limit", "1000000"),
    _amt("sec179_phaseout", "2500000"),
    _rate("bonus_pct", "1.00"),
    _rate("sec163j_ati_pct", "0.30"),
    _amt("sec448c_gross_receipts", "30000000"),
    _rate("rd_asc_rate", "0.14"),
    _rate("rd_asc_base_pct", "0.50"),
    _rate("rd_asc_startup_rate", "0.06"),
    # States
    *_brackets("ordinary_bracket", "", [("0", "0.02"), ("10000", "0.05")], j="MD"),
    _amt("standard_deduction", "3000", j="MD"),
    _amt("itemized_phaseout_threshold", "200000", j="MD"),
    _rate("itemized_phaseout_rate", "0.075", j="MD"),
    _rate("cg_surtax_rate", "0.02", j="MD"),
    _amt("cg_surtax_agi_threshold", "350000", j="MD"),
    _rate("ptet_rate", "0.08", j="MD"),
    _rate("corp_rate", "0.08", j="MD"),
    *_brackets("ordinary_bracket", "", [("0", "0.05")], j="VA"),
    _amt("standard_deduction", "8000", j="VA"),
    _amt("personal_exemption", "1000", j="VA"),
    _rate("ptet_rate", "0.06", j="VA"),
    _rate("corp_rate", "0.06", j="VA"),
    *_brackets("ordinary_bracket", "", [("0", "0.06")], j="DC"),
    _amt("standard_deduction", "15000", j="DC"),
    _rate("ubt_rate", "0.09", j="DC"),
    _amt("ubt_exemption", "5000", j="DC"),
    _rate("ubt_salary_allowance_pct", "0.30", j="DC"),
    _rate("corp_rate", "0.09", j="DC"),
]


@pytest.fixture
def rates() -> RateTable:
    return RateTable(ROWS)


def pl(code: str, section: str, amount: str, m1: str = "none") -> PLLine:
    return PLLine(code, code, section, m1, Decimal(amount))


def revenue(amount: str) -> PLLine:
    return pl("INC_GROSS_RECEIPTS", "income", amount)


def expense(code: str, amount: str, m1: str = "none") -> PLLine:
    return pl(code, "expense", amount, m1)
