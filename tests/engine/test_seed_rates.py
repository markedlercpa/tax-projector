"""The seeded 2026 rate table: every row has an authority and is unverified."""

import csv
from pathlib import Path

SEED = Path(__file__).resolve().parents[2] / "seed" / "tax_rates_2026.csv"


def test_seed_rows_have_authority_and_are_unverified() -> None:
    with SEED.open() as f:
        rows = list(csv.DictReader(f))
    assert rows
    for r in rows:
        assert r["authority"].strip(), r
        assert r["verified"] == "false", r
        assert "." in (r["rate"] or r["amount"] or "0.") or r["amount"]
