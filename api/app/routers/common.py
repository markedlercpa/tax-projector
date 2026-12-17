import uuid
from typing import TypeVar

from app.tenancy import NOT_FOUND, TenantContext

T = TypeVar("T")


def parse_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as e:
        raise NOT_FOUND from e


def get_or_404[T](ctx: TenantContext, model: type[T], value: str) -> T:
    obj = ctx.db.get(model, parse_id(value))
    if obj is None or getattr(obj, "tenant_id", None) != ctx.tenant_id:
        raise NOT_FOUND
    return obj
