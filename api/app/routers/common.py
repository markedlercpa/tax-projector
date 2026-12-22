import uuid
from typing import TypeVar

from app.tenancy import NOT_FOUND, TenantContext

T = TypeVar("T")


def parse_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as e:
        raise NOT_FOUND from e


# Rows that belong to a company. A family works on the companies it owns, so these may sit
# in another record the request can read. Every other row must belong to the record itself.
COMPANY_ROWS = frozenset(
    {
        "Entity",
        "Account",
        "QboConnection",
        "FixedAsset",
        "FinPeriod",
        "FinBalance",
        "ClosePeriod",
        "CloseTask",
        "FinMeasurable",
        "FinMeasurableValue",
        "FinSettings",
        "QofeAdjustment",
    }
)


def get_or_404[T](ctx: TenantContext, model: type[T], value: str) -> T:
    obj = ctx.db.get(model, parse_id(value))
    tid = getattr(obj, "tenant_id", None)
    ok = ctx.readable(tid) if model.__name__ in COMPANY_ROWS else tid == ctx.tenant_id
    if obj is None or not ok:
        raise NOT_FOUND
    return obj
