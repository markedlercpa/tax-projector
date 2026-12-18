"""Rate table lookups. Values come from the firm ``tax_rate_table``; nothing is typed in code."""

from dataclasses import dataclass
from decimal import Decimal


class RateTableError(LookupError):
    """A required rate row is missing."""


@dataclass(frozen=True)
class RateRow:
    tax_year: int
    jurisdiction: str
    rate_key: str
    filing_status: str  # "" means all statuses
    seq: int
    threshold: Decimal | None
    rate: Decimal | None
    amount: Decimal | None
    authority: str
    verified: bool


@dataclass(frozen=True)
class Bracket:
    floor: Decimal
    rate: Decimal
    authority: str


class RateTable:
    def __init__(self, rows: list[RateRow]) -> None:
        self._rows = list(rows)

    @property
    def verified(self) -> bool:
        return bool(self._rows) and all(r.verified for r in self._rows)

    def _find(
        self, tax_year: int, jurisdiction: str, rate_key: str, filing_status: str
    ) -> list[RateRow]:
        rows = [
            r
            for r in self._rows
            if r.tax_year == tax_year
            and r.jurisdiction == jurisdiction
            and r.rate_key == rate_key
            and r.filing_status == filing_status
        ]
        if not rows and filing_status:
            rows = [
                r
                for r in self._rows
                if r.tax_year == tax_year
                and r.jurisdiction == jurisdiction
                and r.rate_key == rate_key
                and r.filing_status == ""
            ]
        if not rows:
            raise RateTableError(
                f"no rate row for {tax_year} {jurisdiction} {rate_key} {filing_status or 'all'}"
            )
        return sorted(rows, key=lambda r: r.seq)

    def has(
        self, tax_year: int, rate_key: str, filing_status: str = "", jurisdiction: str = "federal"
    ) -> bool:
        try:
            self._find(tax_year, jurisdiction, rate_key, filing_status)
        except RateTableError:
            return False
        return True

    def rate(
        self, tax_year: int, rate_key: str, filing_status: str = "", jurisdiction: str = "federal"
    ) -> tuple[Decimal, str]:
        row = self._find(tax_year, jurisdiction, rate_key, filing_status)[0]
        if row.rate is None:
            raise RateTableError(f"{rate_key} has no rate value")
        return row.rate, row.authority

    def amount(
        self, tax_year: int, rate_key: str, filing_status: str = "", jurisdiction: str = "federal"
    ) -> tuple[Decimal, str]:
        row = self._find(tax_year, jurisdiction, rate_key, filing_status)[0]
        if row.amount is None:
            raise RateTableError(f"{rate_key} has no amount value")
        return row.amount, row.authority

    def brackets(
        self, tax_year: int, rate_key: str, filing_status: str, jurisdiction: str = "federal"
    ) -> list[Bracket]:
        rows = self._find(tax_year, jurisdiction, rate_key, filing_status)
        out: list[Bracket] = []
        for r in rows:
            if r.threshold is None or r.rate is None:
                raise RateTableError(f"bracket row {rate_key} seq {r.seq} is incomplete")
            out.append(Bracket(floor=r.threshold, rate=r.rate, authority=r.authority))
        if out[0].floor != 0:
            raise RateTableError(f"{rate_key} {filing_status}: first bracket must start at 0")
        return out


# Rows whose threshold or amount is a count, ratio or holding period, not dollars.
UNINDEXED_KEYS = frozenset(
    {"qsbs_exclusion_pct", "sec68_numerator", "sec68_denominator", "ctc_phaseout_per_step"}
)


def project_rates(
    table: RateTable, years: list[int], index: Decimal
) -> tuple[RateTable, list[str]]:
    """Extend the table to later years that have no rows of their own: the latest year's rows
    carried forward, with dollar thresholds and amounts grown by ``index`` a year (a planning
    assumption, unverified). Rows whose authority says "not indexed" keep their amounts."""
    rows = list(table._rows)
    have = {r.tax_year for r in rows}
    notes: list[str] = []
    if not have:
        return table, notes
    for y in sorted(years):
        if y in have:
            continue
        src = max(h for h in have if h < y) if any(h < y for h in have) else min(have)
        n = y - src
        factor = (Decimal(1) + index) ** n

        def grow(v: Decimal | None, fixed: bool, factor: Decimal = factor) -> Decimal | None:
            if v is None or fixed or not index:
                return v
            return (v * factor).quantize(Decimal(1))

        note = f"planning assumption: {src} value carried to {y}" + (
            f", grown {index * 100:.2f}% a year" if index else ", not indexed"
        )
        for r in [r for r in rows if r.tax_year == src]:
            fixed = "not indexed" in r.authority.lower() or r.rate_key in UNINDEXED_KEYS
            rows.append(
                RateRow(
                    y,
                    r.jurisdiction,
                    r.rate_key,
                    r.filing_status,
                    r.seq,
                    grow(r.threshold, fixed),
                    r.rate,
                    grow(r.amount, fixed),
                    f"{r.authority}; {note}",
                    False,
                )
            )
        have.add(y)
        notes.append(f"{y} uses {src} rates and thresholds ({note}).")
    return RateTable(rows), notes
