"""Fixed asset register, basis roll-forward and the multi-year projector. Synthetic rates
(see conftest); MACRS checked against the IRS optional tables (Pub. 946 Appendix A)."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ez_engine import PlanEntity, PlanInput, PlanOwnership, PlanTaxpayer, RateTable, compute_plan
from ez_engine.depreciation import Asset, AssetClass, compute_depreciation, macrs_schedule
from ez_engine.multiyear import ExitInput, Growth, MultiYearInput, compute_multiyear
from ez_engine.rates import project_rates
from tests.engine.conftest import expense, revenue

D = Decimal
SEED = Path(__file__).resolve().parents[2] / "seed" / "asset_classes.csv"


def load_classes() -> dict[str, AssetClass]:
    with SEED.open() as f:
        return {
            r["key"]: AssetClass(
                r["key"],
                r["label"],
                D(r["recovery_years"]),
                r["method"],
                r["convention"],
                r["property_type"],
                r["bonus_eligible"] == "true",
                r["sec179_eligible"] == "true",
                r["authority"],
            )
            for r in csv.DictReader(f)
        }


CLASSES = load_classes()


def test_seed_classes_have_authority() -> None:
    with SEED.open() as f:
        for r in csv.DictReader(f):
            assert r["authority"].strip()
            assert r["verified"] == "false"


# Pub. 946 Table A-1 (half-year), A-5 (mid-quarter, 4th quarter), A-6 (27.5-year, July),
# A-7a (39-year, January): percentages of the depreciable basis.
@pytest.mark.parametrize(
    ("life", "method", "conv", "pis", "table"),
    [
        (
            "5",
            "200DB",
            "HY",
            date(2026, 3, 1),
            ["20.00", "32.00", "19.20", "11.52", "11.52", "5.76"],
        ),
        (
            "7",
            "200DB",
            "HY",
            date(2026, 3, 1),
            ["14.29", "24.49", "17.49", "12.49", "8.93", "8.92", "8.93", "4.46"],
        ),
        ("15", "150DB", "HY", date(2026, 3, 1), ["5.00", "9.50", "8.55", "7.70", "6.93", "6.23"]),
        (
            "5",
            "200DB",
            "MQ",
            date(2026, 11, 1),
            ["5.00", "38.00", "22.80", "13.68", "10.94", "9.58"],
        ),
        ("27.5", "SL", "MM", date(2026, 7, 1), ["1.667", "3.636", "3.636"]),
        ("39", "SL", "MM", date(2026, 12, 1), ["0.107", "2.564", "2.564"]),
    ],
)
def test_macrs_matches_irs_tables(
    life: str, method: str, conv: str, pis: date, table: list[str]
) -> None:
    cost = D(100000)
    sched = macrs_schedule(cost, D(life), method, conv, pis)
    assert sum(d for d, _ in sched) == cost
    for (dep, _), pct in zip(sched, table, strict=False):
        assert abs(dep - cost * D(pct) / 100) <= D(10)


def asset(aid: str = "a1", cls: str = "furn_7", cost: str = "100000", **kw) -> Asset:  # type: ignore[no-untyped-def]
    kw.setdefault("placed_in_service", date(2026, 3, 1))
    return Asset(aid, aid.upper(), cls, D(cost), **kw)


def test_bonus_and_sec179(rates: RateTable) -> None:
    a = asset(sec179=D(30000))
    r = compute_depreciation([a], CLASSES, 2026, rates)
    assert r.sec179 == D(30000) and r.bonus == D(70000) and r.regular == 0
    b = asset(bonus_elect_out=True)
    r = compute_depreciation([b], CLASSES, 2026, rates)
    assert r.bonus == 0 and r.regular == D("14285.71")
    # Sec. 179 phase-out: limit 1,000,000 reduced by cost over 2,500,000.
    big = asset(cost="3000000", sec179=D(1000000), bonus_elect_out=True)
    r = compute_depreciation([big], CLASSES, 2026, rates)
    assert r.sec179 == D(500000)
    assert any("exceeds the allowable" in f for f in r.flags)


def test_mid_quarter_applies(rates: RateTable) -> None:
    a = asset("a1", "comp_5", "10000", bonus_elect_out=True, placed_in_service=date(2026, 2, 1))
    b = asset("a2", "comp_5", "90000", bonus_elect_out=True, placed_in_service=date(2026, 11, 1))
    r = compute_depreciation([a, b], CLASSES, 2026, rates)
    assert {x.convention for x in r.rows} == {"MQ"}
    q1 = next(x for x in r.rows if x.asset_id == "a1")
    assert q1.depreciation == D("3500.00")  # 10,000 x 35% (Table A-2, first quarter)
    assert any("Mid-quarter" in f for f in r.flags)


def test_disposal_recapture(rates: RateTable) -> None:
    a = asset(
        cls="comp_5",
        bonus_pct=D(0),
        placed_in_service=date(2024, 5, 1),
        disposed_on=date(2026, 6, 30),
        sale_price=D(60000),
    )
    r = compute_depreciation([a], CLASSES, 2026, rates)
    row = r.rows[0]
    assert row.depreciation == D("9600.00")  # half of 19.20%
    assert row.accumulated == D("61600.00")
    assert row.gain == D("21600.00") and row.recapture_1245 == D("21600.00")
    assert r.ordinary_gain == D("21600.00") and r.sec1231_gain == 0


def test_land_and_building(rates: RateTable) -> None:
    land = asset("l", "land", "200000")
    bldg = asset("b", "nonres_39", "390000", placed_in_service=date(2026, 1, 15))
    r = compute_depreciation([land, bldg], CLASSES, 2026, rates)
    assert next(x for x in r.rows if x.asset_id == "l").depreciation == 0
    assert next(x for x in r.rows if x.asset_id == "b").depreciation == D("9583.33")


def scorp(**kw) -> PlanEntity:  # type: ignore[no-untyped-def]
    lines = kw.pop(
        "lines",
        (
            revenue("300000"),
            expense("EXP_OFFICER_COMP", "100000"),
            expense("EXP_DEPRECIATION", "10000"),
        ),
    )
    return PlanEntity("s1", "S1", "1120-S", lines, **kw)


def plan(ent: PlanEntity, owner_inputs: dict[str, str] | None = None) -> PlanInput:
    tp = PlanTaxpayer(
        "p1",
        "P1",
        "mfj",
        D(100000),
        "",
        {},
        {"s1": {k: D(v) for k, v in (owner_inputs or {}).items()}},
    )
    return PlanInput(2026, (ent,), (tp,), (PlanOwnership("p1", "taxpayer", "s1", D(100)),), CLASSES)


def test_register_replaces_book_depreciation(rates: RateTable) -> None:
    e = scorp(assets=(asset(bonus_elect_out=True),))
    res = compute_plan(plan(e), rates)
    # Book income 190,000; tax depreciation 14,285.71 replaces book 10,000.
    assert res.entities[0].ordinary_business_income == D("185714.29")
    assert res.depreciation["s1"].total == D("14285.71")


def test_disposal_gain_flows(rates: RateTable) -> None:
    a = asset(
        cls="comp_5",
        bonus_pct=D(0),
        placed_in_service=date(2024, 5, 1),
        disposed_on=date(2026, 6, 30),
        sale_price=D(60000),
    )
    e = scorp(assets=(a,), lines=(revenue("300000"), expense("EXP_OFFICER_COMP", "100000")))
    res = compute_plan(plan(e), rates)
    # 200,000 - 9,600 depreciation + 21,600 recapture.
    assert res.entities[0].ordinary_business_income == D("212000.00")


def test_basis_order_and_suspended_loss(rates: RateTable) -> None:
    e = scorp(lines=(revenue("50000"), expense("EXP_OFFICER_COMP", "100000")))
    res = compute_plan(plan(e, {"beginning_basis": "30000", "distributions": "10000"}), rates)
    b = res.basis[0]
    # Distributions first (30,000 -> 20,000), then the 50,000 loss: 20,000 allowed.
    assert b.distributions == D(10000) and b.distribution_gain == 0
    assert b.loss_allowed_stock == D(20000) and b.loss_suspended == D(30000)
    assert b.ending_stock == 0
    trace = {t.key: t for t in res.taxpayers[0].trace}
    assert trace["1040.k1_after_basis.s1"].value == D("-20000.00")


def test_debt_basis_and_distribution_gain(rates: RateTable) -> None:
    e = scorp(lines=(revenue("80000"), expense("EXP_OFFICER_COMP", "100000")))
    res = compute_plan(
        plan(
            e, {"beginning_basis": "5000", "beginning_debt_basis": "50000", "distributions": "8000"}
        ),
        rates,
    )
    b = res.basis[0]
    assert b.distribution_gain == D(3000)
    assert b.loss_allowed_debt == D(20000) and b.ending_debt == D(30000)
    lt = {t.key: t for t in res.taxpayers[0].trace}["1040.capital_gain"].inputs["long_term"]
    assert D(lt) == D(3000)


def test_project_rates(rates: RateTable) -> None:
    rt, notes = project_rates(rates, [2026, 2027, 2028], D("0.10"))
    assert rt.amount(2028, "sec179_limit")[0] == D(1210000)
    assert rt.has(2027, "bonus_pct") and "2028" in notes[1]
    flat, _ = project_rates(rates, [2027], D(0))
    assert flat.amount(2027, "sec179_limit")[0] == D(1000000)


def test_multiyear_growth_and_basis_roll(rates: RateTable) -> None:
    mi = MultiYearInput(
        plan(scorp(), {"beginning_basis": "10000"}),
        years=3,
        growth=(Growth(revenue=D("0.10")), Growth(revenue=D("0.10"))),
    )
    r = compute_multiyear(mi, rates)
    obi = [y.plan.entities[0].ordinary_business_income for y in r.years]
    assert obi == [D("190000.00"), D("220000.00"), D("253000.00")]
    assert r.years[1].plan.basis[0].beginning_stock == r.years[0].plan.basis[0].ending_stock
    assert r.baseline is r.years


def test_exit_stock_sale(rates: RateTable) -> None:
    mi = MultiYearInput(
        plan(scorp(), {"beginning_basis": "10000"}),
        years=3,
        exit=ExitInput(2027, "s1", "stock", D(1000000), D(50000)),
    )
    r = compute_multiyear(mi, rates)
    ex = r.years[1].exit
    assert ex is not None
    ow = ex.owners[0]
    basis = r.baseline[1].plan.basis[0]
    assert ow.basis == basis.ending_stock + basis.ending_debt
    assert ow.capital_gain == D(950000) - ow.basis
    assert ow.niit_excluded == ow.capital_gain
    assert ow.tax_on_exit > 0 and ow.after_tax == ow.proceeds - ow.tax_on_exit
    assert r.years[2].plan.entities[0].ordinary_business_income == 0
    assert r.baseline[2].plan.entities[0].ordinary_business_income > 0


def test_exit_c_corp_asset_sale(rates: RateTable) -> None:
    c = PlanEntity(
        "s1",
        "C1",
        "1120",
        (revenue("300000"), expense("EXP_OFFICER_COMP", "100000")),
        assets=(asset(cls="comp_5", bonus_pct=D(0), placed_in_service=date(2025, 1, 1)),),
    )
    mi = MultiYearInput(
        plan(c, {"beginning_basis": "100000"}),
        years=2,
        exit=ExitInput(2026, "s1", "asset", D(500000), equipment_value=D(80000)),
    )
    r = compute_multiyear(mi, rates)
    ex = r.years[0].exit
    assert ex is not None
    # 2025: 20,000; 2026 (half year on disposal): 16,000; basis 64,000; value 80,000.
    assert ex.recapture_1245 == D(16000)
    assert ex.goodwill_gain == D(420000)
    assert ex.corporate_tax > 0
    ow = ex.owners[0]
    assert ow.proceeds == D(500000) - ex.corporate_tax
    assert ow.capital_gain == ow.proceeds - D(100000)
    assert ow.niit_excluded == 0
