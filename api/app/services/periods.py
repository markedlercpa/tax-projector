"""Fiscal periods. The fiscal year for a plan is the entity year ending in the plan tax year
(Sec. 706(a) for K-1 timing)."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


@dataclass(frozen=True)
class PlanPeriods:
    cy_start: date
    cy_end: date
    cy_ytd_end: date
    py_start: date
    py_end: date
    py_ytd_end: date
    months_covered: int


def plan_periods(tax_year: int, fye_month: int, ytd_end: date) -> PlanPeriods:
    cy_end = month_end(tax_year, fye_month)
    cy_start = month_end(tax_year - 1, fye_month) + timedelta(days=1)
    if not cy_start <= ytd_end <= cy_end:
        raise ValueError("YTD period end must fall in the current fiscal year")
    if ytd_end != month_end(ytd_end.year, ytd_end.month):
        raise ValueError("YTD period end must be a month end")
    months = (ytd_end.year - cy_start.year) * 12 + ytd_end.month - cy_start.month + 1
    if months >= 12:
        raise ValueError("YTD period end must leave at least one remaining month")
    py_end = month_end(tax_year - 1, fye_month)
    py_start = month_end(tax_year - 2, fye_month) + timedelta(days=1)
    py_ytd_end = month_end(ytd_end.year - 1, ytd_end.month)
    return PlanPeriods(cy_start, cy_end, ytd_end, py_start, py_end, py_ytd_end, months)
