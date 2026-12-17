"""Edler Zain tax planning engine.

Pure functions only. Inputs are plain dataclasses built from a plan snapshot; outputs are
results plus a calculation trace for every computed line. All money is ``decimal.Decimal``.
No rate, bracket, limit or phase-out is typed here: every one is read from a ``RateTable``.
"""

from ez_engine.book_to_tax import PLLine
from ez_engine.entity import EntityInput, EntityResult, Flow, OwnerEdge, QbiItem, compute_entity
from ez_engine.individual import Form1040Input, Form1040Result, compute_1040
from ez_engine.money import D, cents
from ez_engine.plan import (
    PlanEntity,
    PlanInput,
    PlanOwnership,
    PlanResult,
    PlanTaxpayer,
    StructureError,
    compute_plan,
    plan_result_dict,
)
from ez_engine.projections import (
    METHODS,
    ProjectionInput,
    ProjectionResult,
    compute_projection,
)
from ez_engine.rates import RateRow, RateTable, RateTableError
from ez_engine.trace import TraceLine

__all__ = [
    "METHODS",
    "D",
    "EntityInput",
    "EntityResult",
    "Flow",
    "Form1040Input",
    "Form1040Result",
    "OwnerEdge",
    "PLLine",
    "PlanEntity",
    "PlanInput",
    "PlanOwnership",
    "PlanResult",
    "PlanTaxpayer",
    "ProjectionInput",
    "ProjectionResult",
    "QbiItem",
    "RateRow",
    "RateTable",
    "RateTableError",
    "StructureError",
    "TraceLine",
    "cents",
    "compute_1040",
    "compute_entity",
    "compute_plan",
    "compute_projection",
    "plan_result_dict",
]
