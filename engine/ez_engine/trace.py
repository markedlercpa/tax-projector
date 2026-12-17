"""Calculation trace: every computed line says what went in, the rule and the authority."""

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class TraceLine:
    key: str
    label: str
    value: Decimal
    rule: str
    authority: str
    inputs: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "value": str(self.value),
            "rule": self.rule,
            "authority": self.authority,
            "inputs": dict(self.inputs),
        }


class Tracer:
    """Collects trace lines under one prefix. ``add`` rounds to cents and returns the value."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.lines: list[TraceLine] = []

    def add(
        self, key: str, label: str, value: Decimal, rule: str, authority: str, **inputs: object
    ) -> Decimal:
        from ez_engine.money import cents

        v = cents(value)
        self.lines.append(
            TraceLine(
                key=f"{self.prefix}.{key}",
                label=label,
                value=v,
                rule=rule,
                authority=authority,
                inputs={k: str(x) for k, x in inputs.items()},
            )
        )
        return v
