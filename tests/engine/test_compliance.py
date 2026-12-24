"""Compliance arithmetic: apportionment, book straight-line depreciation and the M-1 roll.
Synthetic amounts; weights passed in as the seed rate table would supply them."""

from datetime import date
from decimal import Decimal

from ez_engine.compliance import FactorInput, M1Item, apportion, book_straight_line, m1_schedule

D = Decimal


def test_single_sales_factor() -> None:
    r = apportion(
        "MD",
        FactorInput(sales=D(300000), payroll=D(150000)),
        FactorInput(sales=D(500000), payroll=D(200000)),
        {"sales": D(1), "payroll": D(0), "property": D(0)},
        "Md. Code, Tax-Gen. § 10-402(d)(2)(v)",
    )
    assert r.pct == D("0.600000")
    assert r.sales_factor == D("0.600000")


def test_double_weighted_sales_and_missing_factor() -> None:
    w = {"sales": D(2), "payroll": D(1), "property": D(1)}
    everywhere = FactorInput(D(500000), D(200000), D(0), D(50000))
    r = apportion("VA", FactorInput(D(100000), D(50000)), everywhere, w, "Va. Code § 58.1-408")
    # (2 x 0.20 + 0.25 + 0) / 4
    assert r.pct == D("0.162500")
    # No property anywhere: that factor drops and the weights left are used.
    r2 = apportion(
        "VA",
        FactorInput(D(100000), D(50000)),
        FactorInput(D(500000), D(200000)),
        w,
        "Va. Code § 58.1-408",
    )
    assert r2.pct == D("0.216667")  # (2 x 0.20 + 0.25) / 3
    assert r2.flags


def test_factor_over_one_is_flagged() -> None:
    r = apportion(
        "DC",
        FactorInput(sales=D(600)),
        FactorInput(sales=D(500)),
        {"sales": D(1)},
        "x",
    )
    assert any("more than" in f or "100" in f for f in r.flags)


def test_book_straight_line_calendar_and_fiscal() -> None:
    b = book_straight_line(D(60000), date(2026, 3, 15), 60, date(2026, 12, 31))
    assert (b.beginning_accumulated, b.current, b.ending_accumulated) == (
        D("0.00"),
        D("10000.00"),
        D("10000.00"),
    )
    b2 = book_straight_line(D(60000), date(2026, 3, 15), 60, date(2027, 12, 31))
    assert b2.beginning_accumulated == D("10000.00") and b2.current == D("12000.00")
    # Fiscal year ending June 30, 2027: July 2026 through June 2027.
    f = book_straight_line(D(60000), date(2026, 3, 15), 60, date(2027, 6, 30))
    assert f.beginning_accumulated == D("4000.00") and f.current == D("12000.00")
    # Disposed in May 2027: no depreciation in the month of disposal.
    d = book_straight_line(D(60000), date(2026, 3, 15), 60, date(2027, 12, 31), date(2027, 5, 10))
    assert d.current == D("4000.00")
    # Fully depreciated caps at cost.
    full = book_straight_line(D(1200), date(2020, 1, 1), 12, date(2026, 12, 31))
    assert full.ending_accumulated == D("1200.00") and full.current == D("0.00")


def test_m1_roll_and_sign_flag() -> None:
    items = [
        M1Item("meals", "Meals", "3b", "add", D(2000), "permanent", "computed"),
        M1Item("dep", "Depreciation", "6a", "subtract", D(-1500), "temporary", "computed"),
        M1Item("odd", "Odd", "3", "add", D(-10), "permanent", "manual"),
    ]
    r = m1_schedule(D(100000), items)
    assert r.additions == D("1990.00")
    assert r.subtractions == D("1500.00")
    assert r.income_per_return == D("100490.00")
    assert any("Odd" in f for f in r.flags)
