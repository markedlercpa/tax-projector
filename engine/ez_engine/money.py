"""Money helpers. Decimal only; never float."""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def D(value: str | int | Decimal) -> Decimal:  # noqa: N802
    """Build a Decimal from a string, int or Decimal. Floats are refused."""
    if isinstance(value, float):
        raise TypeError("float is not allowed for money or rates; pass a string")
    return Decimal(value)


def cents(value: Decimal) -> Decimal:
    """Round to cents, half up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)
