"""Edler Zain tax planning engine.

Pure functions only. Inputs are plain dataclasses built from a plan snapshot; outputs are
results plus a calculation trace for every computed line. All money is ``decimal.Decimal``.
No rate, bracket, limit or phase-out is typed here: every one is read from a ``RateTable``.
"""

from ez_engine.individual import Form1040Input, Form1040Result, compute_1040
from ez_engine.money import D, cents
from ez_engine.projections import (
    METHODS,
    ProjectionInput,
    ProjectionResult,
    compute_projection,
)
from ez_engine.rates import RateRow, RateTable, RateTableError
from ez_engine.s_corp import (
    Form1120SInput,
    Form1120SResult,
    OwnerShare,
    PLLine,
    compute_1120s,
)
from ez_engine.trace import TraceLine

__all__ = [
    "D",
    "METHODS",
    "Form1040Input",
    "Form1040Result",
    "Form1120SInput",
    "Form1120SResult",
    "OwnerShare",
    "PLLine",
    "ProjectionInput",
    "ProjectionResult",
    "RateRow",
    "RateTable",
    "RateTableError",
    "TraceLine",
    "cents",
    "compute_1040",
    "compute_1120s",
    "compute_projection",
]
