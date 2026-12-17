"""Form 1065 and the 1040 self-employment tax it drives. Rates are synthetic test values."""

from ez_engine import (
    D,
    Form1040Input,
    Form1065Input,
    K1Income,
    OwnerShare,
    PLLine,
    RateTable,
    compute_1040,
    compute_1065,
)


def _inp(owners: tuple[OwnerShare, ...]) -> Form1065Input:
    return Form1065Input(
        entity_id="p1",
        entity_name="Test LLC",
        tax_year=2026,
        lines=(
            PLLine("INC_GROSS_RECEIPTS", "Sales", "income", "none", D("400000")),
            PLLine("EXP_GUARANTEED_PAYMENTS", "GP", "expense", "guaranteed_payment", D("60000")),
            PLLine("EXP_MEALS", "Meals", "expense", "meals", D("4000")),
            PLLine("EXP_RENT", "Rent", "expense", "none", D("136000")),
        ),
        owners=owners,
    )


def test_obi_gp_and_k1s(rates: RateTable) -> None:
    r = compute_1065(
        _inp((OwnerShare("a", "Partner A", D("60")), OwnerShare("b", "Partner B", D("40")))),
        rates,
    )
    assert r.book_income == D("200000.00")
    assert r.guaranteed_payments == D("60000.00")
    assert r.ordinary_business_income == D("202000.00")  # + 50% of meals
    a, b = r.k1s
    assert (a.ordinary_income, a.guaranteed_payments, a.se_earnings) == (
        D("121200.00"),
        D("36000.00"),
        D("157200.00"),
    )
    assert b.ordinary_income == D("80800.00") and b.guaranteed_payments == D("24000.00")
    assert any("Sec. 1402(a)(13)" in f for f in r.flags)
    assert any(t.key == "1065.obi" and "Sec. 702(a)(8)" in t.authority for t in r.trace)


def test_ownership_not_100_blocks_k1(rates: RateTable) -> None:
    r = compute_1065(_inp((OwnerShare("a", "Partner A", D("50")),)), rates)
    assert r.k1s == []
    assert any("not 100%" in f for f in r.flags)


def _1040(se: str, gp: str, ordinary: str, fs: str = "single", w2: str = "0") -> Form1040Input:
    return Form1040Input(
        taxpayer_id="t",
        taxpayer_name="T",
        tax_year=2026,
        filing_status=fs,
        w2_wages=D(w2),
        k1s=(K1Income("p1", "Test LLC", D(ordinary), D(gp), D(se)),),
    )


def test_se_tax_below_wage_base(rates: RateTable) -> None:
    # net 90,000 (x0.90); SS 10% = 9,000; Medicare 2% = 1,800; deduction 50% = 5,400
    r = compute_1040(_1040("100000", "20000", "80000"), rates)
    assert r.se_tax == D("10800.00")
    assert r.se_tax_deduction == D("5400.00")
    assert r.agi == D("94600.00")  # 80,000 + 20,000 - 5,400
    assert r.guaranteed_payments == D("20000.00")
    assert r.total_federal_tax == r.income_tax + r.se_tax


def test_se_wage_base_reduced_by_w2_for_single(rates: RateTable) -> None:
    # net 180,000; room = 100,000 - 30,000 W-2 = 70,000; SS 7,000; Medicare 3,600
    r = compute_1040(_1040("200000", "0", "200000", w2="30000"), rates)
    assert r.se_tax == D("10600.00")


def test_se_mfj_flags_wage_base_assumption(rates: RateTable) -> None:
    r = compute_1040(_1040("200000", "0", "200000", fs="mfj", w2="30000"), rates)
    assert r.se_tax == D("13600.00")  # room is the full 100,000: 10,000 + 3,600
    assert any("one spouse" in f for f in r.flags)


def test_qbi_excludes_gp_and_attributable_se_deduction(rates: RateTable) -> None:
    r = compute_1040(_1040("100000", "20000", "80000"), rates)
    qbi = next(t for t in r.trace if t.key == "1040.qbi_deduction")
    # attributable SE deduction = 5,400 x 80,000 / 100,000 = 4,320; QBI = 75,680
    assert qbi.inputs["qbi"] == "75680.00"


def test_se_below_minimum_is_zero(rates: RateTable) -> None:
    r = compute_1040(_1040("300", "0", "300"), rates)
    assert r.se_tax == D("0.00") and r.se_tax_deduction == D("0.00")


def test_s_corp_k1_has_no_se_tax(rates: RateTable) -> None:
    inp = Form1040Input("t", "T", 2026, "single", D("0"), (K1Income("s1", "S Co", D("100000")),))
    r = compute_1040(inp, rates)
    assert r.se_tax == D("0.00")
    assert not any(t.key == "1040.se_tax" for t in r.trace)
