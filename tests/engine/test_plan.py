"""Whole-plan engine tests with synthetic rates (see conftest). Every expected number is worked
by hand from those rates."""

from decimal import Decimal

import pytest

from ez_engine import (
    PlanEntity,
    PlanInput,
    PlanOwnership,
    PlanTaxpayer,
    RateTable,
    StructureError,
    compute_plan,
)
from ez_engine.individual import Form1040Result
from tests.engine.conftest import expense, pl, revenue

D = Decimal


def own(
    owner: str, owned: str, pct: str = "100", kind: str = "taxpayer", **kw: bool
) -> PlanOwnership:
    return PlanOwnership(owner, kind, owned, D(pct), **kw)


def person(
    pid: str = "p1", fs: str = "mfj", w2: str = "0", state: str = "", **inputs: str
) -> PlanTaxpayer:
    return PlanTaxpayer(pid, pid.upper(), fs, D(w2), state, {k: D(v) for k, v in inputs.items()})


def run(rates: RateTable, entities, people, ownership):  # type: ignore[no-untyped-def]
    return compute_plan(PlanInput(2026, tuple(entities), tuple(people), tuple(ownership)), rates)


def p_of(res, pid: str = "p1") -> Form1040Result:  # type: ignore[no-untyped-def]
    return next(p for p in res.taxpayers if p.taxpayer_id == pid)


def ent(res, eid: str):  # type: ignore[no-untyped-def]
    return next(e for e in res.entities if e.entity_id == eid)


def scorp(eid: str = "s1", rev: str = "300000", officer: str = "100000", **kw) -> PlanEntity:  # type: ignore[no-untyped-def]
    lines = (revenue(rev), expense("EXP_OFFICER_COMP", officer))
    return PlanEntity(eid, eid.upper(), "1120-S", lines, **kw)


def test_s_corp_to_1040(rates: RateTable) -> None:
    res = run(rates, [scorp()], [person(w2="100000")], [own("p1", "s1")])
    p = p_of(res).lines
    assert ent(res, "s1").ordinary_business_income == D("200000.00")
    assert p["agi"] == D("300000.00")
    assert p["qbi_deduction"] == D("40000.00")
    assert p["taxable_income"] == D("230000.00")
    assert p["income_tax"] == D("57000.00")
    assert p["amt"] == 0 and p["niit"] == 0 and p["additional_medicare"] == 0
    assert p["total_federal_tax"] == D("57000.00")
    assert res.marginal["p1"] == D("0.3000")


def test_partnership_guaranteed_payments_and_limited_partner(rates: RateTable) -> None:
    lines = (revenue("200000"), expense("EXP_GUARANTEED_PAYMENTS", "50000", "guaranteed_payment"))
    res = run(
        rates,
        [PlanEntity("lp", "LP", "1065", lines)],
        [person("a", "single"), person("b", "single")],
        [own("a", "lp", "50"), own("b", "lp", "50", limited_partner=True)],
    )
    a, b = (p_of(res, x).lines for x in ("a", "b"))
    assert a["se_tax"] == D("10800.00") and a["se_tax_deduction"] == D("5400.00")
    assert b["se_tax"] == D("2700.00")
    flows = {f.owner_id: f for f in ent(res, "lp").flows}
    assert flows["a"].se_earnings == D("100000.00")
    assert flows["b"].se_earnings == D("25000.00")


@pytest.mark.parametrize(
    ("rev", "sstb", "expected"),
    [("550000", False, "25000.00"), ("480000", False, "55500.00"), ("480000", True, "27750.00")],
)
def test_qbi_wage_limit_and_phase_in(rates: RateTable, rev: str, sstb: bool, expected: str) -> None:
    res = run(
        rates, [scorp(rev=rev, officer="50000", sstb=sstb)], [person(w2="50000")], [own("p1", "s1")]
    )
    assert p_of(res).lines["qbi_deduction"] == D(expected)


def test_capital_gain_worksheet(rates: RateTable) -> None:
    res = run(rates, [], [person(interest_income="80000", lt_capital_gain="100000")], [])
    p = p_of(res).lines
    assert p["taxable_income"] == D("150000.00")
    assert p["income_tax"] == D("23000.00")
    assert p["amt"] == 0
    assert p["total_federal_tax"] == D("23000.00")


def test_multi_tier_partnerships(rates: RateTable) -> None:
    opco = PlanEntity("op", "OpCo", "1065", (revenue("100000"),))
    hold = PlanEntity("hold", "HoldCo", "1065", (expense("EXP_PROFESSIONAL", "10000"),))
    res = run(
        rates,
        [hold, opco],
        [person("a"), person("b"), person("c")],
        [
            own("hold", "op", "60", "entity"),
            own("c", "op", "40"),
            own("a", "hold", "50"),
            own("b", "hold", "50"),
        ],
    )
    assert res.order == ["op", "hold"]
    assert ent(res, "hold").ordinary_business_income == D("50000.00")
    a = p_of(res, "a")
    assert a.lines["k1_income"] == D("25000.00")
    assert p_of(res, "c").lines["k1_income"] == D("40000.00")
    flow = next(f for f in ent(res, "hold").flows if f.owner_id == "a")
    assert sorted(q.qbi for q in flow.qbi_items) == [D("-5000.00"), D("30000.00")]


def test_disregarded_entities(rates: RateTable) -> None:
    llc = PlanEntity("llc", "LLC", "Disregarded", (revenue("50000"), expense("EXP_RENT", "20000")))
    solo = PlanEntity("solo", "Solo", "Disregarded", (revenue("60000"),))
    res = run(
        rates,
        [scorp(rev="100000", officer="0"), llc, solo],
        [person()],
        [own("p1", "s1"), own("s1", "llc", kind="entity"), own("p1", "solo")],
    )
    assert ent(res, "s1").ordinary_business_income == D("130000.00")
    assert ent(res, "solo").return_form == "Schedule C"
    assert res.folded == {"llc": "included in S1", "solo": "Schedule C"}
    flow = next(f for f in ent(res, "solo").flows)
    assert flow.se_earnings == D("60000.00")
    assert p_of(res).lines["se_tax"] > 0


def test_cycle_is_an_error(rates: RateTable) -> None:
    a = PlanEntity("a", "A", "1065", ())
    b = PlanEntity("b", "B", "1065", ())
    with pytest.raises(StructureError, match="cycle"):
        run(rates, [a, b], [], [own("b", "a", kind="entity"), own("a", "b", kind="entity")])


def test_c_corp_nol_and_dividends(rates: RateTable) -> None:
    c = PlanEntity(
        "c",
        "C",
        "1120",
        (revenue("1000000"), expense("EXP_OTHER", "600000")),
        inputs={"nol_carryforward": D("400000"), "dividends_paid": D("50000")},
    )
    res = run(rates, [c], [person()], [own("p1", "c")])
    e = ent(res, "c")
    assert e.ordinary_business_income == D("80000.00")
    assert e.federal_tax == D("20000.00")
    p = p_of(res).lines
    assert p["qualified_dividends"] == D("50000.00")
    assert res.corporate_federal == D("20000.00")


def test_c_corp_state_tax_is_deducted(rates: RateTable) -> None:
    c = PlanEntity(
        "c",
        "C",
        "1120",
        (revenue("1000000"), expense("EXP_OTHER", "600000")),
        state="MD",
        inputs={"nol_carryforward": D("400000")},
    )
    e = ent(run(rates, [c], [person()], [own("p1", "c")]), "c")
    assert e.state_tax == D("32000.00")
    assert e.ordinary_business_income == D("73600.00")
    assert e.federal_tax == D("18400.00")


def test_md_ptet_and_resident_credit(rates: RateTable) -> None:
    s = scorp(rev="100000", officer="0", state="MD", ptet_elected=True)
    res = run(rates, [s], [person(state="MD")], [own("p1", "s1")])
    e = ent(res, "s1")
    assert e.state_tax == D("8000.00")
    assert e.ordinary_business_income == D("92000.00")
    st = p_of(res).state
    assert st is not None
    assert st.state_tax == D("4150.00")
    assert st.ptet_credit == D("8000.00")
    assert st.total_tax == D("-3850.00")
    assert p_of(res).lines["salt"] == D("4150.00")


def test_dc_ubt(rates: RateTable) -> None:
    p = PlanEntity("p", "P", "1065", (revenue("100000"),), state="DC")
    res = run(rates, [p], [person("a"), person("b")], [own("a", "p", "50"), own("b", "p", "50")])
    e = ent(res, "p")
    assert e.state_tax == D("5850.00")
    assert e.ordinary_business_income == D("94150.00")


def test_business_interest_limit(rates: RateTable) -> None:
    s = PlanEntity(
        "s1",
        "S1",
        "1120-S",
        (
            revenue("1000000"),
            expense("EXP_INTEREST", "500000"),
            expense("EXP_DEPRECIATION", "100000"),
        ),
        inputs={"avg_gross_receipts": D("40000000")},
    )
    e = ent(run(rates, [s], [person()], [own("p1", "s1")]), "s1")
    assert e.ordinary_business_income == D("600000.00")


def test_bonus_and_section_179(rates: RateTable) -> None:
    s = PlanEntity(
        "s1",
        "S1",
        "1120-S",
        (revenue("500000"),),
        inputs={
            "qualified_property_additions": D("200000"),
            "sec179_elected": D("50000"),
            "book_depreciation_on_additions": D("20000"),
        },
    )
    e = ent(run(rates, [s], [person()], [own("p1", "s1")]), "s1")
    assert e.ordinary_business_income == D("320000.00")


def test_amt_from_iso(rates: RateTable) -> None:
    res = run(rates, [], [person(w2="300000", iso_bargain_element="400000")], [])
    p = p_of(res).lines
    assert p["income_tax"] == D("69000.00")
    assert p["amt"] == D("95000.00")
    assert p["additional_medicare"] == D("500.00")
    assert p["total_federal_tax"] == D("164500.00")


def test_estimates_prior_year_safe_harbor(rates: RateTable) -> None:
    tp = person(w2="100000", prior_year_total_tax="40000", prior_year_agi="200000")
    res = run(rates, [scorp()], [tp], [own("p1", "s1")])
    p = p_of(res)
    assert p.lines["estimate_required"] == D("44000.00")
    assert [e["due_date"] for e in p.estimates] == [
        "2026-04-15",
        "2026-06-15",
        "2026-09-15",
        "2027-01-15",
    ]
    assert {e["required"] for e in p.estimates} == {"11000.00"}


def test_child_tax_credit_phase_out(rates: RateTable) -> None:
    res = run(rates, [], [person(w2="410500", children_under_17="2")], [])
    assert p_of(res).lines["ctc"] == D("3450.00")


def test_basis_limit_suspends_loss(rates: RateTable) -> None:
    s = PlanEntity("s1", "S1", "1120-S", (expense("EXP_OTHER", "50000"),))
    tp = PlanTaxpayer(
        "p1", "P1", "mfj", D("0"), owner_inputs={"s1": {"beginning_basis": D("20000")}}
    )
    res = run(rates, [s], [tp], [own("p1", "s1")])
    p = p_of(res)
    assert p.lines["k1_income"] == D("-20000.00")
    assert any("suspended by basis" in f for f in p.flags)


def test_passive_loss_suspended(rates: RateTable) -> None:
    s = scorp(rev="50000", officer="0")
    res = run(
        rates,
        [s],
        [person(rental_income="-80000")],
        [own("p1", "s1", material_participation=False)],
    )
    p = p_of(res)
    assert p.lines["passive_income"] == 0
    assert p.lines["agi"] == 0
    assert any("Passive losses of 30000.00" in f for f in p.flags)


def test_excess_business_loss(rates: RateTable) -> None:
    sc = PlanEntity("sc", "SC", "Schedule C", (expense("EXP_OTHER", "700000"),))
    res = run(rates, [sc], [person()], [own("p1", "sc")])
    assert p_of(res).lines["total_income"] == D("-500000.00")


@pytest.mark.parametrize(("w2", "salt"), [("600000", "10000.00"), ("520000", "34000.00")])
def test_salt_cap_phase_down(rates: RateTable, w2: str, salt: str) -> None:
    res = run(rates, [], [person(w2=w2, real_estate_taxes="50000")], [])
    assert p_of(res).lines["salt"] == D(salt)


def test_research_credit_flows_to_owner(rates: RateTable) -> None:
    s = scorp(inputs={"qre_current": D("100000")})
    res = run(rates, [s], [person(w2="100000")], [own("p1", "s1")])
    assert ent(res, "s1").rd_credit == D("6000.00")
    assert p_of(res).lines["rd_credit"] == D("6000.00")
    assert p_of(res).lines["total_federal_tax"] == D("51000.00")


def test_s_corp_entity_owner_is_flagged(rates: RateTable) -> None:
    hold = PlanEntity("h", "H", "1065", ())
    res = run(
        rates,
        [scorp(), hold],
        [person("a"), person("b")],
        [own("h", "s1", kind="entity"), own("a", "h", "50"), own("b", "h", "50")],
    )
    assert any("Sec. 1361(b)(1)(B)" in f for f in ent(res, "s1").flags)


def test_separately_stated_items_flow(rates: RateTable) -> None:
    lines = (
        revenue("100000"),
        pl("INC_INTEREST", "other_income", "10000", "sep_interest"),
        pl("EXP_CHARITABLE", "other_expense", "5000", "sep_charitable"),
    )
    res = run(rates, [PlanEntity("s1", "S1", "1120-S", lines)], [person()], [own("p1", "s1")])
    e = ent(res, "s1")
    assert e.ordinary_business_income == D("100000.00")
    f = e.flows[0]
    assert f.interest == D("10000.00") and f.charitable == D("5000.00")
    assert p_of(res).lines["interest"] == D("10000.00")


def outside(owner: str, owned: str, pct: str, otype: str = "corporation") -> PlanOwnership:
    return PlanOwnership(owner, "outside", owned, D(pct), owner_type=otype, owner_name="Cocomedia")


def test_outside_owner_share_stops_at_the_k1(rates: RateTable) -> None:
    op = PlanEntity("op", "OpCo", "1065", (revenue("100000"),))
    res = run(rates, [op], [person()], [own("p1", "op", "40"), outside("cm", "op", "60")])
    e = ent(res, "op")
    shares = {f.owner_id: f.ordinary_income for f in e.flows}
    assert shares == {"p1": D("40000.00"), "cm": D("60000.00")}
    assert next(f for f in e.flows if f.owner_id == "cm").owner_kind == "outside"
    assert p_of(res).lines["k1_income"] == D("40000.00")
    assert not any("has no owner" in w for w in res.warnings)


def test_outside_corporation_breaks_s_election(rates: RateTable) -> None:
    res = run(rates, [scorp()], [person()], [own("p1", "s1", "70"), outside("cm", "s1", "30")])
    assert any("Cocomedia" in f and "1362(d)(2)" in f for f in ent(res, "s1").flags)
    ok = run(
        rates,
        [scorp()],
        [person()],
        [own("p1", "s1", "70"), outside("x", "s1", "30", "individual")],
    )
    assert not any("eligible S shareholder" in f for f in ent(ok, "s1").flags)


def test_outside_dividends_do_not_reach_people(rates: RateTable) -> None:
    c = PlanEntity("c", "C", "1120", (revenue("200000"),), inputs={"dividends_paid": D("10000")})
    res = run(rates, [c], [person()], [own("p1", "c", "25"), outside("cm", "c", "75")])
    assert p_of(res).lines["qualified_dividends"] == D("2500.00")


def test_disregarded_into_outside_owner_is_an_error(rates: RateTable) -> None:
    d = PlanEntity("d", "D", "Disregarded", (revenue("1000"),))
    with pytest.raises(StructureError, match="outside owner"):
        run(rates, [d], [], [outside("cm", "d", "100")])
