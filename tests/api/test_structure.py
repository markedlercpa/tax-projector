"""Ownership webs, the structure designer endpoints, planning inputs and scenarios.

All names and amounts are synthetic."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.api.test_plan import sample  # noqa: F401  (fixture)


@pytest.fixture
def web(partner: Any, sample: dict[str, Any]) -> Iterator[dict[str, Any]]:  # noqa: F811
    """A holding company that owns an operating LLC, added beside the sample entity."""
    base = sample["base"]
    made: list[str] = []

    def entity(name: str, form: str, **kw: Any) -> str:
        r = partner.post(
            f"{base}/entities",
            json={
                "legal_name": name,
                "return_form": form,
                "fye_month": 12,
                "books_source": "manual",
                **kw,
            },
        )
        assert r.status_code == 201, r.text
        made.append(r.json()["id"])
        return str(r.json()["id"])

    hold = entity("Zeta Holdings LLC", "1065", state="MD")
    opco = entity("Zeta Operating LLC", "Disregarded")
    yield {"base": base, "hold": hold, "opco": opco, "entity": entity, **sample}
    for eid in reversed(made):
        partner.delete(f"{base}/entities/{eid}")


def _own(partner: Any, base: str, **body: Any) -> Any:
    return partner.post(f"{base}/ownership", json=body)


def test_entity_owner_and_cycle_rejected(partner: Any, web: dict[str, Any]) -> None:
    base = web["base"]
    r = _own(
        partner, base, owner_entity_id=web["hold"], owned_entity_id=web["opco"], profit_pct="100"
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["owner_kind"] == "entity" and out["owner_id"] == web["hold"]
    loop = _own(
        partner, base, owner_entity_id=web["opco"], owned_entity_id=web["hold"], profit_pct="10"
    )
    assert loop.status_code == 422 and "loop" in loop.json()["detail"]
    self_own = _own(
        partner, base, owner_entity_id=web["hold"], owned_entity_id=web["hold"], profit_pct="10"
    )
    assert self_own.status_code == 422
    both = _own(
        partner,
        base,
        owner_entity_id=web["hold"],
        owner_taxpayer_id=web["taxpayer"],
        owned_entity_id=web["opco"],
        profit_pct="1",
    )
    assert both.status_code == 422


def test_over_100_percent_rejected(partner: Any, web: dict[str, Any]) -> None:
    base = web["base"]
    assert (
        _own(
            partner,
            base,
            owner_taxpayer_id=web["taxpayer"],
            owned_entity_id=web["hold"],
            profit_pct="60",
        ).status_code
        == 201
    )
    r = _own(
        partner, base, owner_entity_id=web["entity"], owned_entity_id=web["hold"], profit_pct="50"
    )
    assert r.status_code == 422 and "100%" in r.json()["detail"]


def test_structure_issues_and_positions(partner: Any, web: dict[str, Any]) -> None:
    base = web["base"]
    _own(
        partner,
        base,
        owner_taxpayer_id=web["taxpayer"],
        owned_entity_id=web["hold"],
        profit_pct="60",
    )
    s = partner.get(f"{base}/structure").json()
    msgs = [i["message"] for i in s["issues"]]
    assert any("Zeta Holdings LLC ownership totals 60" in m for m in msgs)
    assert any("Zeta Holdings LLC: one owner" in m for m in msgs)
    assert any("Zeta Operating LLC has no owner" in m for m in msgs)
    r = partner.put(
        f"{base}/structure/positions",
        json={
            "nodes": [
                {"kind": "entity", "id": web["hold"], "x": 120.5, "y": 40},
                {"kind": "taxpayer", "id": web["taxpayer"], "x": 0, "y": -80},
            ]
        },
    )
    assert r.status_code == 204, r.text
    s = partner.get(f"{base}/structure").json()
    hold = next(e for e in s["entities"] if e["id"] == web["hold"])
    assert (hold["diagram_x"], hold["diagram_y"]) == (120.5, 40)


def test_viewer_cannot_edit_structure(make_user: Any, web: dict[str, Any]) -> None:
    viewer = make_user("Viewer")
    r = viewer.post(
        f"{web['base']}/ownership",
        json={"owner_entity_id": web["hold"], "owned_entity_id": web["opco"], "profit_pct": "100"},
    )
    assert r.status_code in (403, 404)


def test_multi_tier_flows_through_calculation(partner: Any, web: dict[str, Any]) -> None:
    """Sample S corp is owned 100% by the sample person. The holding company has no books, so
    its tier adds nothing; the plan still calculates through the disregarded entity."""
    base = web["base"]
    _own(
        partner,
        base,
        owner_taxpayer_id=web["taxpayer"],
        owned_entity_id=web["hold"],
        profit_pct="50",
    )
    _own(partner, base, owner_entity_id=web["entity"], owned_entity_id=web["hold"], profit_pct="50")
    _own(partner, base, owner_entity_id=web["hold"], owned_entity_id=web["opco"], profit_pct="100")
    r = partner.post(f"{base}/plans/{web['plan']}/calculate")
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert web["opco"] in res["structure"]["folded"]
    order = res["structure"]["order"]
    assert order.index(web["hold"]) < order.index(web["entity"])
    hold = next(e for e in res["entities"] if e["entity_id"] == web["hold"])
    owners = {k["owner_id"] for k in hold["k1s"]}
    assert owners == {web["taxpayer"], web["entity"]}


def test_owner_input_needs_ownership(partner: Any, web: dict[str, Any]) -> None:
    r = partner.put(
        f"{web['base']}/plans/{web['plan']}/inputs",
        json={
            "values": [
                {
                    "scope": "owner",
                    "taxpayer_id": web["taxpayer"],
                    "entity_id": web["opco"],
                    "key": "beginning_basis",
                    "amount": "1",
                }
            ]
        },
    )
    assert r.status_code == 422 and "does not own" in r.json()["detail"]


def test_unowned_disregarded_entity_blocks_calculation(partner: Any, web: dict[str, Any]) -> None:
    r = partner.post(f"{web['base']}/plans/{web['plan']}/calculate")
    assert r.status_code == 422


def test_plan_inputs_roundtrip(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    web = sample
    base, plan = web["base"], web["plan"]
    url = f"{base}/plans/{plan}/inputs"
    cat = partner.get(url).json()["catalog"]
    assert any(d["key"] == "children_under_17" for d in cat["taxpayer"])
    r = partner.put(
        url,
        json={
            "values": [
                {
                    "scope": "taxpayer",
                    "taxpayer_id": web["taxpayer"],
                    "key": "children_under_17",
                    "amount": "2",
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    calc = partner.post(f"{base}/plans/{plan}/calculate").json()["results"]
    tp = next(t for t in calc["taxpayers"] if t["taxpayer_id"] == web["taxpayer"])
    assert Decimal(tp["ctc"]) + Decimal(tp["actc"]) >= 0
    vals = partner.get(url).json()["values"]
    assert any(v["key"] == "children_under_17" and v["amount"] == "2.00" for v in vals)
    bad = partner.put(
        url,
        json={
            "values": [
                {
                    "scope": "taxpayer",
                    "taxpayer_id": web["taxpayer"],
                    "key": "children_under_17",
                    "amount": "1.5",
                }
            ]
        },
    )
    assert bad.status_code == 422
    wrong_form = partner.put(
        url,
        json={
            "values": [
                {
                    "scope": "entity",
                    "entity_id": web["entity"],
                    "key": "nol_carryforward",
                    "amount": "100",
                }
            ]
        },
    )
    assert wrong_form.status_code == 422
    unknown = partner.put(
        url,
        json={
            "values": [
                {
                    "scope": "taxpayer",
                    "taxpayer_id": web["taxpayer"],
                    "key": "made_up",
                    "amount": "1",
                }
            ]
        },
    )
    assert unknown.status_code == 422
    cleared = partner.put(
        url,
        json={
            "values": [
                {
                    "scope": "taxpayer",
                    "taxpayer_id": web["taxpayer"],
                    "key": "children_under_17",
                    "amount": None,
                }
            ]
        },
    )
    assert cleared.status_code == 200
    assert not any(v["key"] == "children_under_17" for v in partner.get(url).json()["values"])


def test_comp_scenarios(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    r = partner.post(
        f"{sample['base']}/plans/{sample['plan']}/scenarios/compensation",
        json={"entity_id": sample["entity"], "amounts": ["60000", "120000"]},
    )
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert len(rows) >= 2
    assert sum(1 for x in rows if x["is_current"]) == 1
    for x in rows:
        assert Decimal(x["total"]) == Decimal(x["income_tax"]) + Decimal(x["payroll_tax_change"])
    assert any("Rev. Rul. 74-44" in n for n in r.json()["notes"])


def test_entity_choice(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    r = partner.post(
        f"{sample['base']}/plans/{sample['plan']}/scenarios/entity-choice",
        json={"entity_id": sample["entity"]},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    forms = [x["return_form"] for x in out["rows"]]
    assert set(forms) >= {"1120-S", "1120"}
    assert out["qsbs"] is not None and out["qsbs"]["exclusion_cap"]
    s_corp = next(x for x in out["rows"] if x["return_form"] == "1120-S")
    assert s_corp["is_current"] is True
