from ez_engine import D, Form1120SInput, OwnerShare, PLLine, RateTable, compute_1120s


def _inp(owners: tuple[OwnerShare, ...]) -> Form1120SInput:
    return Form1120SInput(
        entity_id="e1",
        entity_name="Test Co",
        tax_year=2026,
        lines=(
            PLLine("INC_GROSS_RECEIPTS", "Sales", "income", "none", D("500000")),
            PLLine("COGS", "COGS", "cogs", "none", D("200000")),
            PLLine("EXP_MEALS", "Meals", "expense", "meals", D("10000")),
            PLLine("EXP_ENTERTAINMENT", "Ent", "expense", "entertainment", D("3000")),
            PLLine("EXP_RENT", "Rent", "expense", "none", D("37000")),
        ),
        owners=owners,
    )


def test_obi_with_m1(rates: RateTable) -> None:
    r = compute_1120s(_inp((OwnerShare("t1", "Owner", D("100")),)), rates)
    assert r.book_income == D("250000.00")
    assert r.meals_nondeductible == D("5000.00")
    assert r.entertainment_nondeductible == D("3000.00")
    assert r.ordinary_business_income == D("258000.00")
    assert len(r.k1s) == 1 and r.k1s[0].ordinary_income == D("258000.00")


def test_meals_rate_from_table(rates: RateTable) -> None:
    r = compute_1120s(_inp((OwnerShare("t1", "Owner", D("100")),)), rates)
    meals = next(t for t in r.trace if t.key == "1120s.m1_meals")
    assert meals.authority == "TEST meals_disallowed_pct"


def test_ownership_not_100_blocks_k1(rates: RateTable) -> None:
    r = compute_1120s(_inp((OwnerShare("t1", "Owner", D("90")),)), rates)
    assert r.k1s == []
    assert any("not 100%" in f for f in r.flags)


def test_negative_meals_not_added(rates: RateTable) -> None:
    inp = Form1120SInput(
        "e1",
        "Co",
        2026,
        (PLLine("EXP_MEALS", "Meals", "expense", "meals", D("-100")),),
        (OwnerShare("t1", "O", D("100")),),
    )
    r = compute_1120s(inp, rates)
    assert r.meals_nondeductible == D("0.00")
