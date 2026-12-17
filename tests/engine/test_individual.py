from decimal import Decimal

import pytest

from ez_engine import D, Form1040Input, RateTable, RateTableError, compute_1040
from ez_engine.individual import K1Income, bracket_tax, bracket_tax_check


def _inp(wages: str, k1: str, fs: str = "mfj") -> Form1040Input:
    return Form1040Input("t1", "Couple", 2026, fs, D(wages), (K1Income("e1", "Co", D(k1)),))


def test_basic_mfj(rates: RateTable) -> None:
    r = compute_1040(_inp("80000", "100000"), rates)
    assert r.agi == D("180000.00")
    assert r.standard_deduction == D("30000.00")
    # TI before QBI 150000; QBI = min(20000, 30000) = 20000
    assert r.qbi_deduction == D("20000.00")
    assert r.taxable_income == D("130000.00")
    # 20000 x .10 + 80000 x .20 + 30000 x .30 = 2000 + 16000 + 9000
    assert r.income_tax == D("27000.00")
    assert r.total_federal_tax == D("27000.00")
    assert not r.checks


def test_qbi_limited_by_taxable_income(rates: RateTable) -> None:
    r = compute_1040(_inp("0", "35000"), rates)
    # TI before QBI 5000 -> QBI ded = 1000
    assert r.qbi_deduction == D("1000.00")


def test_qbi_above_threshold_not_applied(rates: RateTable) -> None:
    r = compute_1040(_inp("300000", "200000"), rates)
    assert r.qbi_deduction == D("0.00")
    assert any("above" in f for f in r.flags)


def test_qbi_flagged_simplified(rates: RateTable) -> None:
    r = compute_1040(_inp("80000", "100000"), rates)
    assert any("simplified" in f for f in r.flags)


def test_negative_k1_no_qbi(rates: RateTable) -> None:
    r = compute_1040(_inp("100000", "-20000"), rates)
    assert r.qbi_deduction == D("0.00")
    assert r.agi == D("80000.00")


def test_zero_income(rates: RateTable) -> None:
    r = compute_1040(_inp("0", "0"), rates)
    assert r.taxable_income == D("0.00") and r.income_tax == D("0.00")


def test_missing_status_raises(rates: RateTable) -> None:
    with pytest.raises(RateTableError):
        compute_1040(_inp("1", "1", fs="hoh"), rates)


def test_every_trace_line_has_authority(rates: RateTable) -> None:
    r = compute_1040(_inp("80000", "100000"), rates)
    keys = {t.key for t in r.trace}
    assert {"1040.agi", "1040.qbi_deduction", "1040.income_tax", "1040.total_federal_tax"} <= keys
    assert all(t.authority for t in r.trace)


@pytest.mark.parametrize("ti", ["0", "1", "19999.99", "20000", "20000.01", "99999", "100000",
                                "100001", "2500000"])
def test_independent_bracket_check(rates: RateTable, ti: str) -> None:
    br = rates.brackets(2026, "ordinary_bracket", "mfj")
    assert abs(bracket_tax(Decimal(ti), br) - bracket_tax_check(Decimal(ti), br)) <= 1
