"""Standard financial KPIs from monthly statements, and EOS-style scorecard status."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ez_engine.finance.statements import Period, months_back, pl_summary, sum_pl
from ez_engine.money import ZERO, cents

HUNDRED = Decimal(100)


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str  # usd | pct | ratio | days | months
    direction: int  # 1 higher is better, -1 lower is better, 0 neutral
    definition: str


def _div(a: Decimal, b: Decimal) -> Decimal | None:
    return None if b == ZERO else a / b


def _days(periods: list[Period]) -> int:
    return sum(p.period_end.day for p in periods)


Calc = Callable[[dict[date, Period], date], Decimal | None]


def _p(ps: dict[date, Period], d: date) -> Period | None:
    return ps.get(d)


def _trail(ps: dict[date, Period], d: date, n: int) -> list[Period] | None:
    ends = months_back(d, n)
    if not all(e in ps for e in ends):
        return None
    return [ps[e] for e in ends]


def _ttm(ps: dict[date, Period], d: date) -> dict[str, Decimal] | None:
    t = _trail(ps, d, 12)
    return None if t is None else pl_summary(sum_pl(t))


def _rev(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else p.revenue


def _gm(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    if p is None:
        return None
    r = _div(p.gross_profit, p.revenue)
    return None if r is None else r * HUNDRED


def _ebitda(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else p.ebitda


def _ebitda_margin(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    if p is None:
        return None
    r = _div(p.ebitda, p.revenue)
    return None if r is None else r * HUNDRED


def _ni(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else p.net_income


def _net_margin(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    if p is None:
        return None
    r = _div(p.net_income, p.revenue)
    return None if r is None else r * HUNDRED


def _bs(key: str) -> Calc:
    def f(ps: dict[date, Period], d: date) -> Decimal | None:
        p = _p(ps, d)
        return None if p is None else p.bs[key]

    return f


def _wc(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else p.current_assets - p.current_liabilities


def _current_ratio(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else _div(p.current_assets, p.current_liabilities)


def _quick_ratio(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else _div(p.bs["cash"] + p.bs["ar"], p.current_liabilities)


def _dso(ps: dict[date, Period], d: date) -> Decimal | None:
    t = _trail(ps, d, 3)
    if t is None:
        return None
    rev = sum((p.revenue for p in t), ZERO)
    per_day = _div(rev, Decimal(_days(t)))
    return None if not per_day else ps[d].bs["ar"] / per_day


def _dpo(ps: dict[date, Period], d: date) -> Decimal | None:
    t = _trail(ps, d, 3)
    if t is None:
        return None
    spend = sum((p.pl["cogs"] + p.pl["opex"] for p in t), ZERO)
    per_day = _div(spend, Decimal(_days(t)))
    return None if not per_day else ps[d].bs["ap"] / per_day


def _burn(ps: dict[date, Period], d: date) -> Decimal | None:
    """Average monthly decrease in cash over the trailing three months (0 if cash grew)."""
    ends = months_back(d, 4)
    if not all(e in ps for e in ends):
        return None
    change = ps[ends[-1]].bs["cash"] - ps[ends[0]].bs["cash"]
    return max(ZERO, -change / 3)


def _runway(ps: dict[date, Period], d: date) -> Decimal | None:
    b = _burn(ps, d)
    if b is None or b == ZERO:
        return None
    return ps[d].bs["cash"] / b


def _rev_yoy(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    py = ps.get(months_back(d, 13)[0])
    if p is None or py is None:
        return None
    r = _div(p.revenue - py.revenue, py.revenue)
    return None if r is None else r * HUNDRED


def _ttm_rev(ps: dict[date, Period], d: date) -> Decimal | None:
    t = _ttm(ps, d)
    return None if t is None else t["revenue"]


def _ttm_ebitda(ps: dict[date, Period], d: date) -> Decimal | None:
    t = _ttm(ps, d)
    return None if t is None else t["ebitda"]


def _debt_to_equity(ps: dict[date, Period], d: date) -> Decimal | None:
    p = _p(ps, d)
    return None if p is None else _div(p.debt, p.equity_total)


METRICS: dict[str, tuple[Metric, Calc]] = {
    m.key: (m, c)
    for m, c in [
        (Metric("revenue", "Revenue", "usd", 1, "Revenue for the month"), _rev),
        (
            Metric("ttm_revenue", "TTM revenue", "usd", 1, "Revenue, trailing twelve months"),
            _ttm_rev,
        ),
        (
            Metric(
                "revenue_yoy",
                "Revenue growth vs prior year",
                "pct",
                1,
                "Month vs same month last year",
            ),
            _rev_yoy,
        ),
        (Metric("gross_margin", "Gross margin", "pct", 1, "Gross profit / revenue"), _gm),
        (Metric("ebitda", "EBITDA", "usd", 1, "Net income + interest + taxes + D&A"), _ebitda),
        (Metric("ebitda_margin", "EBITDA margin", "pct", 1, "EBITDA / revenue"), _ebitda_margin),
        (
            Metric("ttm_ebitda", "TTM EBITDA", "usd", 1, "EBITDA, trailing twelve months"),
            _ttm_ebitda,
        ),
        (Metric("net_income", "Net income", "usd", 1, "Net income for the month"), _ni),
        (Metric("net_margin", "Net margin", "pct", 1, "Net income / revenue"), _net_margin),
        (
            Metric("cash", "Cash", "usd", 1, "Bank balances plus undeposited funds at month end"),
            _bs("cash"),
        ),
        (Metric("ar", "Accounts receivable", "usd", 0, "A/R at month end"), _bs("ar")),
        (Metric("ap", "Accounts payable", "usd", 0, "A/P at month end"), _bs("ap")),
        (
            Metric(
                "working_capital",
                "Working capital",
                "usd",
                1,
                "Current assets less current liabilities",
            ),
            _wc,
        ),
        (
            Metric(
                "current_ratio", "Current ratio", "ratio", 1, "Current assets / current liabilities"
            ),
            _current_ratio,
        ),
        (
            Metric("quick_ratio", "Quick ratio", "ratio", 1, "(Cash + A/R) / current liabilities"),
            _quick_ratio,
        ),
        (Metric("dso", "DSO (days)", "days", -1, "A/R / trailing 3-month revenue per day"), _dso),
        (
            Metric("dpo", "DPO (days)", "days", 0, "A/P / trailing 3-month COGS and opex per day"),
            _dpo,
        ),
        (
            Metric(
                "burn",
                "Monthly burn",
                "usd",
                -1,
                "Average monthly cash decrease, trailing 3 months",
            ),
            _burn,
        ),
        (Metric("runway", "Cash runway (months)", "months", 1, "Cash / monthly burn"), _runway),
        (Metric("debt_to_equity", "Debt to equity", "ratio", -1, "Debt / equity"), _debt_to_equity),
    ]
}


def compute(key: str, periods: dict[date, Period], d: date) -> Decimal | None:
    if key not in METRICS:
        raise KeyError(key)
    v = METRICS[key][1](periods, d)
    if v is None:
        return None
    return cents(v)


def status(value: Decimal | None, goal: Decimal | None, op: str) -> str:
    """EOS scorecard status: on (green), off (red), or none."""
    if value is None or goal is None:
        return "none"
    if op == ">=":
        return "on" if value >= goal else "off"
    if op == "<=":
        return "on" if value <= goal else "off"
    if op == "=":
        return "on" if value == goal else "off"
    raise ValueError(f"unknown operator {op}")
