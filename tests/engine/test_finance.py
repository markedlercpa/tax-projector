"""Finance engine: statements from month-end trial balances, KPIs, 13-week cash, rolling QofE,
valuation and DSCR. All amounts are synthetic."""

from datetime import date
from decimal import Decimal

import pytest

from ez_engine.finance import cashflow13, kpi, qofe
from ez_engine.finance.statements import (
    FinAccount,
    MissingPeriodError,
    build_period,
    build_periods,
    cash_flow,
    default_group,
    month_end,
    months_back,
)

D = Decimal
ACCTS = [
    FinAccount("1", "Operating Checking", "Bank"),
    FinAccount("2", "Accounts Receivable", "Accounts Receivable"),
    FinAccount("3", "Equipment", "Fixed Asset"),
    FinAccount("4", "Accounts Payable", "Accounts Payable"),
    FinAccount("5", "Bank Loan", "Long Term Liability"),
    FinAccount("6", "Owner Equity", "Equity"),
    FinAccount("7", "Sales", "Income"),
    FinAccount("8", "Rent", "Expense"),
    FinAccount("9", "Depreciation Expense", "Expense"),
    FinAccount("10", "Interest Expense", "Other Expense"),
]


def tb(month: int, cash: str, ar: str, eq_fa: str, ap: str, loan: str, sales: str, rent: str,
       dep: str, interest: str) -> dict[str, Decimal]:  # fmt: skip
    """Year-to-date TB (debit positive) built so that it balances; equity is the plug."""
    del month
    v = {
        "1": D(cash), "2": D(ar), "3": D(eq_fa), "4": -D(ap), "5": -D(loan),
        "7": -D(sales), "8": D(rent), "9": D(dep), "10": D(interest),
    }  # fmt: skip
    v["6"] = -sum(v.values(), D(0))
    return v


def books() -> dict[date, dict[str, Decimal]]:
    # Calendar fiscal year. Opening equity is fixed by month 1; each later month adds activity.
    out = {}
    out[month_end(2026, 1)] = tb(
        1, "50000", "20000", "30000", "8000", "40000", "25000", "10000", "500", "200"
    )
    jan = out[month_end(2026, 1)]
    feb = tb(2, "55000", "22000", "29500", "9000", "39000", "52000", "20000", "1000", "400")
    # Keep the same equity account as January (no contributions or distributions).
    plug = -sum((v for k, v in feb.items() if k != "6"), D(0))
    feb["6"] = jan["6"]
    feb["1"] += plug - jan["6"]  # absorb into cash so the TB still balances
    out[month_end(2026, 2)] = feb
    return out


def test_default_groups() -> None:
    assert default_group("Other Current Asset", "Undeposited Funds") == "cash"
    assert default_group("Other Current Liability", "Line of Credit") == "current_debt"
    assert default_group("Expense", "Depreciation") == "depreciation"
    assert default_group("Other Expense", "Interest paid") == "interest"
    assert default_group("Weird", "x") is None


def test_month_activity_and_balance() -> None:
    b = books()
    jan = build_period(ACCTS, b, month_end(2026, 1), 12)
    feb = build_period(ACCTS, b, month_end(2026, 2), 12)
    assert jan.revenue == D("25000.00")
    assert feb.revenue == D("27000.00")  # 52,000 YTD less 25,000
    assert feb.pl["opex"] == D("10000.00")
    assert feb.pl["depreciation"] == D("500.00")
    assert feb.ebitda == D("17000.00")
    assert feb.net_income == D("16300.00")
    assert abs(jan.out_of_balance) < D("0.01")
    assert abs(feb.out_of_balance) < D("0.01")
    cf = cash_flow(feb, jan)
    assert cf.net_change == feb.bs["cash"] - jan.bs["cash"]
    total = cf.operating + cf.investing + cf.financing_debt + cf.financing_equity
    assert total == cf.net_change


def test_missing_prior_month_raises() -> None:
    b = {month_end(2026, 3): books()[month_end(2026, 2)]}
    with pytest.raises(MissingPeriodError):
        build_period(ACCTS, b, month_end(2026, 3), 12)
    assert build_periods(ACCTS, b, [month_end(2026, 3)], 12) == {}


def test_months_back() -> None:
    assert months_back(date(2026, 2, 28), 3) == [
        date(2025, 12, 31),
        date(2026, 1, 31),
        date(2026, 2, 28),
    ]


def test_kpis_and_status() -> None:
    ps = build_periods(ACCTS, books(), list(books()), 12)
    d = month_end(2026, 2)
    assert kpi.compute("revenue", ps, d) == D("27000.00")
    assert kpi.compute("ebitda_margin", ps, d) == D("62.96")
    assert kpi.compute("dso", ps, d) is None  # needs three months
    assert kpi.status(D("10"), D("5"), ">=") == "on"
    assert kpi.status(D("10"), D("5"), "<=") == "off"
    assert kpi.status(None, D("5"), ">=") == "none"


def test_cashflow13_ar_ap_lines() -> None:
    model = {
        "settings": {"as_of": "2026-12-22", "beg_cash": "100000", "min_cash": "50000"},
        "lines": [
            {
                "id": "pay",
                "category": "Payroll",
                "amount": "-20000",
                "sched": {"type": "semimonthly"},
            },
            {
                "id": "rent",
                "category": "Rent",
                "amount": "-5000",
                "sched": {"type": "monthly", "day": 1},
            },
            {
                "id": "one",
                "category": "Tax payment",
                "amount": "-3000",
                "sched": {"type": "once", "date": "2027-01-15"},
            },
        ],
    }
    src = {
        "ar": [
            {"id": "a1", "name": "Cust A", "amount": "10000", "due": "2027-01-05"},  # current
            {"id": "a2", "name": "Cust B", "amount": "4000", "due": "2026-11-30"},  # 22 days late
            {"id": "a3", "name": "Cust C", "amount": "-500", "due": "2026-12-01"},  # credit
        ],
        "ap": [
            {"id": "b1", "name": "Vendor A", "amount": "2000", "due": "2027-01-10"},
            {"id": "b2", "name": "Vendor B", "amount": "800", "due": "2026-12-01"},
        ],
    }
    f = cashflow13.build(model, src)
    assert f.ends[0] == date(2026, 12, 25)
    assert len(f.ends) == 13
    out = f.as_dict()
    s = out["summary"]
    assert isinstance(s, dict)
    # Receipts: 10,000 current + 90% of 4,000 = 13,600
    assert D(s["total_receipts"]) == D("13600.00")
    assert D(s["held_back_ar"]) == D("400.00")
    assert any(e.reason == "Unapplied credit or deposit" for e in f.excluded)
    # Ending cash ties to beginning + receipts + disbursements
    assert f.ending[-1] == f.beginning[0] + sum(f.receipts) + sum(f.disbursements)
    rent = [x for x in f.flows if x.category == "Rent"]
    assert {x.date for x in rent} == {date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)}


def test_cashflow13_override_and_cap() -> None:
    model = {
        "settings": {"as_of": "2026-12-22", "beg_cash": "0"},
        "lines": [
            {
                "id": "x",
                "category": "Owner draw",
                "amount": "-1000",
                "cap": "2500",
                "sched": {"type": "weekly"},
            },
        ],
        "overrides": [
            {
                "target": "ar",
                "match": {"name": "slow"},
                "set": {"exclude": True},
                "note": "dispute",
            },
            {"target": "ar", "match": {"id": "a2"}, "set": {"date": "2027-02-01"}},
        ],
    }
    src = {
        "ar": [
            {"id": "a1", "name": "Slow Co", "amount": "5000", "due": "2026-10-01"},
            {"id": "a2", "name": "Fast Co", "amount": "1000", "due": "2026-10-01"},
        ]
    }
    f = cashflow13.build(model, src)
    draws = [x for x in f.flows if x.category == "Owner draw"]
    assert sum((x.amount for x in draws), D(0)) == D("-2500.00")
    fast = [x for x in f.flows if x.name == "Fast Co"]
    assert len(fast) == 1 and fast[0].date == date(2027, 2, 1) and fast[0].amount == D("1000.00")
    assert not [x for x in f.flows if x.name == "Slow Co"]


def test_qofe_valuation_dscr() -> None:
    ps = build_periods(ACCTS, books(), list(books()), 12)
    adj = [qofe.Adjustment("1", month_end(2026, 2), "nonrecurring", "Legal settlement", D("2000"))]
    r = qofe.rolling_qofe(ps, adj, month_end(2026, 2))
    feb = r.months[-1]
    assert feb.adjusted_ebitda == D("19000.00")
    assert r.ttm_adjusted is None
    v = qofe.valuation(
        D("1000000"),
        {
            "multiple_low": "3",
            "multiple_base": "4",
            "multiple_high": "5",
            "debt": "500000",
            "cash": "100000",
            "transaction_costs": "50000",
        },
    )
    cases = v["cases"]
    assert isinstance(cases, dict)
    assert cases["base"]["enterprise_value"] == "4000000.00"
    assert cases["base"]["equity_value"] == "3550000.00"
    d = qofe.dscr(
        D("1000000"),
        {"capex": "100000", "loan_amount": "1000000", "loan_rate_pct": "0", "loan_years": "10"},
    )
    assert d["new_debt_service"] == "100000.00"
    assert d["dscr"] == "9.00"
    assert d["meets_threshold"] is True
    assert qofe.annual_payment(D("100000"), D("6"), D("10")) == D("13322.46")
