"""Edler Zain tax planning engine.

Pure functions only. Inputs are plain dataclasses built from a plan snapshot; outputs are
results plus a calculation trace for every computed line. All money is ``decimal.Decimal``.
No rate, bracket, limit or phase-out is typed here: every one is read from a ``RateTable``.
"""

from ez_engine.book_to_tax import OwnerShare, PLLine
from ez_engine.c_corp import Form1120Input, Form1120Result, compute_1120
from ez_engine.individual import Form1040Input, Form1040Result, K1Income, compute_1040
from ez_engine.money import D, cents
from ez_engine.partnership import Form1065Input, Form1065Result, PartnerK1, compute_1065
from ez_engine.projections import (
    METHODS,
    ProjectionInput,
    ProjectionResult,
    compute_projection,
)
from ez_engine.rates import RateRow, RateTable, RateTableError
from ez_engine.s_corp import Form1120SInput, Form1120SResult, compute_1120s
from ez_engine.trace import TraceLine

__all__ = [
    "METHODS",
    "D",
    "Form1040Input",
    "Form1040Result",
    "Form1065Input",
    "Form1065Result",
    "Form1120Input",
    "Form1120Result",
    "Form1120SInput",
    "Form1120SResult",
    "K1Income",
    "OwnerShare",
    "PLLine",
    "PartnerK1",
    "ProjectionInput",
    "ProjectionResult",
    "RateRow",
    "RateTable",
    "RateTableError",
    "TraceLine",
    "cents",
    "compute_1040",
    "compute_1065",
    "compute_1120",
    "compute_1120s",
    "compute_projection",
]
