"""Monthly financial statements from month-end trial balances.

Input balances are what a trial balance run from the start of the fiscal year to a month end
reports: balance sheet accounts carry their cumulative balance and income statement accounts
carry the fiscal year-to-date amount. Balances are signed debit-positive.
"""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ez_engine.money import ZERO, cents

# Statement groups: key -> (label, statement, normal sign). Sign +1 means debit-positive is
# shown as positive (assets, expenses); -1 means credit balances are shown as positive.
GROUPS: dict[str, tuple[str, str, int]] = {
    "revenue": ("Revenue", "pl", -1),
    "cogs": ("Cost of revenue", "pl", 1),
    "opex": ("Operating expenses", "pl", 1),
    "depreciation": ("Depreciation and amortization", "pl", 1),
    "other_income": ("Other income", "pl", -1),
    "other_expense": ("Other expense", "pl", 1),
    "interest": ("Interest expense", "pl", 1),
    "income_tax": ("Income taxes", "pl", 1),
    "cash": ("Cash", "bs", 1),
    "ar": ("Accounts receivable", "bs", 1),
    "inventory": ("Inventory and WIP", "bs", 1),
    "other_current_assets": ("Other current assets", "bs", 1),
    "fixed_assets": ("Fixed assets, net", "bs", 1),
    "other_assets": ("Other assets", "bs", 1),
    "ap": ("Accounts payable", "bs", -1),
    "credit_cards": ("Credit cards", "bs", -1),
    "accrued_liabilities": ("Accrued and other current liabilities", "bs", -1),
    "deferred_revenue": ("Deferred revenue", "bs", -1),
    "current_debt": ("Lines of credit and current debt", "bs", -1),
    "long_term_debt": ("Long-term debt", "bs", -1),
    "equity": ("Equity", "bs", -1),
}
PL_GROUPS = [k for k, v in GROUPS.items() if v[1] == "pl"]
BS_GROUPS = [k for k, v in GROUPS.items() if v[1] == "bs"]
CURRENT_ASSETS = ("cash", "ar", "inventory", "other_current_assets")
CURRENT_LIABILITIES = (
    "ap",
    "credit_cards",
    "accrued_liabilities",
    "deferred_revenue",
    "current_debt",
)
NWC_ASSETS = ("ar", "inventory", "other_current_assets")
NWC_LIABILITIES = ("ap", "credit_cards", "accrued_liabilities", "deferred_revenue")
DEBT = ("current_debt", "long_term_debt")


def _has(name: str, *words: str) -> bool:
    n = name.lower()
    return any(w in n for w in words)


def default_group(acct_type: str, name: str) -> str | None:
    """Statement group from the QuickBooks account type and name. None for an unknown type."""
    t = acct_type.strip()
    if t == "Income":
        return "revenue"
    if t == "Cost of Goods Sold":
        return "cogs"
    if t in ("Expense", "Other Expense"):
        if _has(name, "depreciation", "amortization"):
            return "depreciation"
        if _has(name, "interest"):
            return "interest"
        if _has(name, "income tax", "federal tax", "state tax"):
            return "income_tax"
        return "opex" if t == "Expense" else "other_expense"
    if t == "Other Income":
        return "other_income"
    if t == "Bank":
        return "cash"
    if t == "Accounts Receivable":
        return "ar"
    if t == "Other Current Asset":
        if _has(name, "undeposited"):
            return "cash"
        if _has(name, "inventory", "work in process", "work in progress", "wip"):
            return "inventory"
        return "other_current_assets"
    if t == "Fixed Asset":
        return "fixed_assets"
    if t == "Other Asset":
        return "other_assets"
    if t == "Accounts Payable":
        return "ap"
    if t == "Credit Card":
        return "credit_cards"
    if t == "Other Current Liability":
        if _has(name, "deferred revenue", "unearned", "customer deposit"):
            return "deferred_revenue"
        if _has(name, "line of credit", "loan", "note payable", "notes payable", "current portion"):
            return "current_debt"
        return "accrued_liabilities"
    if t == "Long Term Liability":
        return "long_term_debt"
    if t == "Equity":
        return "equity"
    return None


@dataclass(frozen=True)
class FinAccount:
    id: str
    name: str
    acct_type: str
    group: str | None = None  # override; None uses default_group

    def resolved_group(self) -> str | None:
        return self.group or default_group(self.acct_type, self.name)


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def prior_month_end(d: date) -> date:
    return month_end(d.year - 1, 12) if d.month == 1 else month_end(d.year, d.month - 1)


def fiscal_start_month(fye_month: int) -> int:
    return fye_month % 12 + 1


def is_first_fiscal_month(d: date, fye_month: int) -> bool:
    return d.month == fiscal_start_month(fye_month)


def months_back(d: date, n: int) -> list[date]:
    """n month ends ending at d, oldest first."""
    out = [d]
    for _ in range(n - 1):
        out.append(prior_month_end(out[-1]))
    return list(reversed(out))


@dataclass
class Line:
    account_id: str
    name: str
    amount: Decimal

    def as_dict(self) -> dict[str, str]:
        return {"account_id": self.account_id, "name": self.name, "amount": str(self.amount)}


@dataclass
class Period:
    """One month: P&L activity for the month and the balance sheet at its end."""

    period_end: date
    pl: dict[str, Decimal]
    bs: dict[str, Decimal]
    pl_lines: dict[str, list[Line]]
    bs_lines: dict[str, list[Line]]
    flags: list[str] = field(default_factory=list)

    # Derived P&L
    @property
    def revenue(self) -> Decimal:
        return self.pl["revenue"]

    @property
    def gross_profit(self) -> Decimal:
        return self.pl["revenue"] - self.pl["cogs"]

    @property
    def ebitda(self) -> Decimal:
        p = self.pl
        return self.gross_profit - p["opex"] + p["other_income"] - p["other_expense"]

    @property
    def operating_income(self) -> Decimal:
        return self.gross_profit - self.pl["opex"] - self.pl["depreciation"]

    @property
    def net_income(self) -> Decimal:
        p = self.pl
        return self.ebitda - p["depreciation"] - p["interest"] - p["income_tax"]

    # Derived balance sheet
    @property
    def current_assets(self) -> Decimal:
        return sum((self.bs[k] for k in CURRENT_ASSETS), ZERO)

    @property
    def total_assets(self) -> Decimal:
        return self.current_assets + self.bs["fixed_assets"] + self.bs["other_assets"]

    @property
    def current_liabilities(self) -> Decimal:
        return sum((self.bs[k] for k in CURRENT_LIABILITIES), ZERO)

    @property
    def total_liabilities(self) -> Decimal:
        return self.current_liabilities + self.bs["long_term_debt"]

    @property
    def equity_total(self) -> Decimal:
        """Equity accounts plus the year-to-date net income not yet closed to equity."""
        return self.bs["equity"] + self.bs_ytd_income

    bs_ytd_income: Decimal = ZERO

    @property
    def debt(self) -> Decimal:
        return sum((self.bs[k] for k in DEBT), ZERO)

    @property
    def nwc(self) -> Decimal:
        """Net working capital excluding cash and debt (cash-free, debt-free basis)."""
        return sum((self.bs[k] for k in NWC_ASSETS), ZERO) - sum(
            (self.bs[k] for k in NWC_LIABILITIES), ZERO
        )

    @property
    def out_of_balance(self) -> Decimal:
        return self.total_assets - self.total_liabilities - self.equity_total

    def summary(self) -> dict[str, str]:
        return {
            "revenue": str(self.revenue),
            "cogs": str(self.pl["cogs"]),
            "gross_profit": str(self.gross_profit),
            "opex": str(self.pl["opex"]),
            "ebitda": str(self.ebitda),
            "depreciation": str(self.pl["depreciation"]),
            "operating_income": str(self.operating_income),
            "other_income": str(self.pl["other_income"]),
            "other_expense": str(self.pl["other_expense"]),
            "interest": str(self.pl["interest"]),
            "income_tax": str(self.pl["income_tax"]),
            "net_income": str(self.net_income),
            "cash": str(self.bs["cash"]),
            "ar": str(self.bs["ar"]),
            "ap": str(self.bs["ap"]),
            "current_assets": str(self.current_assets),
            "total_assets": str(self.total_assets),
            "current_liabilities": str(self.current_liabilities),
            "total_liabilities": str(self.total_liabilities),
            "equity": str(self.equity_total),
            "debt": str(self.debt),
            "nwc": str(self.nwc),
        }

    def as_dict(self) -> dict[str, object]:
        return {
            "period_end": self.period_end.isoformat(),
            "pl": {k: str(v) for k, v in self.pl.items()},
            "bs": {k: str(v) for k, v in self.bs.items()},
            "pl_lines": {k: [ln.as_dict() for ln in v] for k, v in self.pl_lines.items()},
            "bs_lines": {k: [ln.as_dict() for ln in v] for k, v in self.bs_lines.items()},
            "ytd_income": str(self.bs_ytd_income),
            "summary": self.summary(),
            "out_of_balance": str(self.out_of_balance),
            "flags": list(self.flags),
        }


Balances = Mapping[date, Mapping[str, Decimal]]


class MissingPeriodError(LookupError):
    pass


def _ytd_pl(accounts: list[FinAccount], bal: Mapping[str, Decimal]) -> dict[str, Decimal]:
    out = {k: ZERO for k in PL_GROUPS}
    for a in accounts:
        g = a.resolved_group()
        if g in out:
            out[g] += bal.get(a.id, ZERO) * GROUPS[g][2]
    return out


def build_period(
    accounts: list[FinAccount], balances: Balances, period_end: date, fye_month: int
) -> Period:
    """Statements for the month ending period_end. Needs the prior month's balances unless the
    month opens the fiscal year."""
    if period_end not in balances:
        raise MissingPeriodError(f"no trial balance for {period_end.isoformat()}")
    cur = balances[period_end]
    first = is_first_fiscal_month(period_end, fye_month)
    prev = None if first else balances.get(prior_month_end(period_end))
    flags: list[str] = []
    if not first and prev is None:
        raise MissingPeriodError(
            f"no trial balance for {prior_month_end(period_end).isoformat()}, needed for the "
            f"month of {period_end.isoformat()}"
        )
    pl = {k: ZERO for k in PL_GROUPS}
    bs = {k: ZERO for k in BS_GROUPS}
    pl_lines: dict[str, list[Line]] = {k: [] for k in PL_GROUPS}
    bs_lines: dict[str, list[Line]] = {k: [] for k in BS_GROUPS}
    unknown: list[str] = []
    for a in accounts:
        g = a.resolved_group()
        c = cur.get(a.id, ZERO)
        if g is None:
            if c != ZERO:
                unknown.append(a.name)
            continue
        sign = GROUPS[g][2]
        if GROUPS[g][1] == "pl":
            amt = c - (prev.get(a.id, ZERO) if prev is not None else ZERO)
            v = cents(amt * sign)
            pl[g] += v
            if v != ZERO:
                pl_lines[g].append(Line(a.id, a.name, v))
        else:
            v = cents(c * sign)
            bs[g] += v
            if v != ZERO:
                bs_lines[g].append(Line(a.id, a.name, v))
    if unknown:
        flags.append(
            "Accounts with no statement group are left out: " + ", ".join(sorted(unknown)[:10])
        )
    ytd = _ytd_pl(accounts, cur)
    ytd_ni = (
        ytd["revenue"]
        - ytd["cogs"]
        - ytd["opex"]
        - ytd["depreciation"]
        + ytd["other_income"]
        - ytd["other_expense"]
        - ytd["interest"]
        - ytd["income_tax"]
    )
    p = Period(period_end, pl, bs, pl_lines, bs_lines, flags, bs_ytd_income=cents(ytd_ni))
    if abs(p.out_of_balance) >= Decimal("1"):
        flags.append(
            f"The balance sheet is out of balance by {p.out_of_balance} at "
            f"{period_end.isoformat()}; check the trial balance."
        )
    return p


def build_periods(
    accounts: list[FinAccount], balances: Balances, ends: list[date], fye_month: int
) -> dict[date, Period]:
    """Every month in ends that can be built; months that cannot are skipped."""
    out: dict[date, Period] = {}
    for d in sorted(ends):
        try:
            out[d] = build_period(accounts, balances, d, fye_month)
        except MissingPeriodError:
            continue
    return out


@dataclass
class CashFlow:
    period_end: date
    net_income: Decimal
    depreciation: Decimal
    working_capital: dict[str, Decimal]
    operating: Decimal
    investing: Decimal
    financing_debt: Decimal
    financing_equity: Decimal
    net_change: Decimal
    beginning_cash: Decimal
    ending_cash: Decimal

    def as_dict(self) -> dict[str, object]:
        return {
            "period_end": self.period_end.isoformat(),
            "net_income": str(self.net_income),
            "depreciation": str(self.depreciation),
            "working_capital": {k: str(v) for k, v in self.working_capital.items()},
            "operating": str(self.operating),
            "investing": str(self.investing),
            "financing_debt": str(self.financing_debt),
            "financing_equity": str(self.financing_equity),
            "net_change": str(self.net_change),
            "beginning_cash": str(self.beginning_cash),
            "ending_cash": str(self.ending_cash),
        }


def cash_flow(cur: Period, prev: Period) -> CashFlow:
    """Indirect-method cash flow for cur's month from the two balance sheets. Investing is
    the change in fixed and other assets before depreciation; financing equity is the change
    in total equity less net income (contributions less distributions)."""
    ni = cur.net_income
    dep = cur.pl["depreciation"]
    wc: dict[str, Decimal] = {}
    for k in NWC_ASSETS:
        wc[k] = -(cur.bs[k] - prev.bs[k])
    for k in NWC_LIABILITIES:
        wc[k] = cur.bs[k] - prev.bs[k]
    operating = ni + dep + sum(wc.values(), ZERO)
    investing = -(cur.bs["fixed_assets"] - prev.bs["fixed_assets"] + dep) - (
        cur.bs["other_assets"] - prev.bs["other_assets"]
    )
    fin_debt = cur.debt - prev.debt
    fin_eq = (cur.equity_total - prev.equity_total) - ni
    net = cur.bs["cash"] - prev.bs["cash"]
    return CashFlow(
        cur.period_end,
        ni,
        dep,
        wc,
        cents(operating),
        cents(investing),
        cents(fin_debt),
        cents(fin_eq),
        cents(net),
        prev.bs["cash"],
        cur.bs["cash"],
    )


def sum_pl(periods: list[Period]) -> dict[str, Decimal]:
    """Add the P&L of several months (a quarter, a year to date or a trailing twelve)."""
    out = {k: ZERO for k in PL_GROUPS}
    for p in periods:
        for k in PL_GROUPS:
            out[k] += p.pl[k]
    return out


def pl_summary(pl: Mapping[str, Decimal]) -> dict[str, Decimal]:
    gp = pl["revenue"] - pl["cogs"]
    ebitda = gp - pl["opex"] + pl["other_income"] - pl["other_expense"]
    ni = ebitda - pl["depreciation"] - pl["interest"] - pl["income_tax"]
    return {
        **pl,
        "gross_profit": gp,
        "ebitda": ebitda,
        "operating_income": gp - pl["opex"] - pl["depreciation"],
        "net_income": ni,
    }
