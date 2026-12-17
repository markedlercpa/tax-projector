"""Form 1120. Rates are synthetic test values."""

from ez_engine import D, Form1120Input, PLLine, RateTable, compute_1120


def _inp(sales: str) -> Form1120Input:
    return Form1120Input(
        entity_id="c1",
        entity_name="Test Corp",
        tax_year=2026,
        lines=(
            PLLine("INC_GROSS_RECEIPTS", "Sales", "income", "none", D(sales)),
            PLLine("EXP_ENTERTAINMENT", "Ent", "expense", "entertainment", D("2000")),
            PLLine("EXP_MEALS", "Meals", "expense", "meals", D("6000")),
            PLLine("EXP_RENT", "Rent", "expense", "none", D("92000")),
        ),
    )


def test_taxable_income_and_tax(rates: RateTable) -> None:
    r = compute_1120(_inp("300000"), rates)
    assert r.book_income == D("200000.00")
    assert r.taxable_income == D("205000.00")  # + 2,000 entertainment + 3,000 meals
    assert r.income_tax == D("51250.00")  # 25% test rate
    tax = next(t for t in r.trace if t.key == "1120.income_tax")
    assert tax.authority.startswith("TEST corp_rate")


def test_loss_has_no_tax_and_flags_nol(rates: RateTable) -> None:
    r = compute_1120(_inp("50000"), rates)
    assert r.taxable_income == D("0.00") and r.income_tax == D("0.00")
    assert any("Sec. 172" in f and "Projected loss" in f for f in r.flags)
