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


def _seed_table():  # type: ignore[no-untyped-def]
    from decimal import Decimal

    from ez_engine import RateRow, RateTable

    def dec(v: str) -> Decimal | None:
        return Decimal(v) if v else None

    with SEED.open() as f:
        rows = [
            RateRow(
                int(r["tax_year"]),
                r["jurisdiction"],
                r["rate_key"],
                r["filing_status"],
                int(r["seq"]),
                dec(r["threshold"]),
                dec(r["rate"]),
                dec(r["amount"]),
                r["authority"],
                False,
            )
            for r in csv.DictReader(f)
        ]
    return RateTable(rows)


def test_every_feature_runs_on_the_seeded_table() -> None:
    """Smoke test: each state, form and feature finds its rows in the 2026 seed."""
    from decimal import Decimal as D  # noqa: N817

    from ez_engine import PlanEntity, PlanInput, PlanOwnership, PlanTaxpayer, compute_plan
    from tests.engine.conftest import expense, revenue

    table = _seed_table()
    big = {
        "qualified_property_additions": D("100000"),
        "sec179_elected": D("10000"),
        "avg_gross_receipts": D("40000000"),
        "qre_current": D("50000"),
        "qre_prior3_avg": D("30000"),
    }
    lines = (
        revenue("900000"),
        expense("EXP_OFFICER_COMP", "150000"),
        expense("EXP_INTEREST", "50000"),
    )
    for st in ("MD", "VA", "DC"):
        for fs in ("mfj", "single", "mfs", "hoh"):
            ents = (
                PlanEntity("s", "S", "1120-S", lines, st, False, True, big),
                PlanEntity("p", "P", "1065", lines, st, True, True),
                PlanEntity("c", "C", "1120", lines, st, inputs={"dividends_paid": D("1000")}),
                PlanEntity("d", "D", "Disregarded", (revenue("40000"),)),
            )
            tp = PlanTaxpayer(
                "t",
                "T",
                fs,
                D("150000"),
                st,
                {
                    "children_under_17": D("2"),
                    "lt_capital_gain": D("20000"),
                    "real_estate_taxes": D("12000"),
                    "charitable_cash": D("5000"),
                    "local_tax_rate": D("3.2"),
                    "hsa_contribution": D("4000"),
                    "prior_year_total_tax": D("90000"),
                },
            )
            own = (
                PlanOwnership("t", "taxpayer", "s", D("100")),
                PlanOwnership("t", "taxpayer", "p", D("50")),
                PlanOwnership("s", "entity", "p", D("50")),
                PlanOwnership("t", "taxpayer", "c", D("100")),
                PlanOwnership("t", "taxpayer", "d", D("100")),
            )
            res = compute_plan(PlanInput(2026, ents, (tp,), own), table)
            assert res.taxpayers[0].total_federal_tax > 0
            assert res.taxpayers[0].state is not None
