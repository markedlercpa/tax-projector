"""Fixed asset register, basis in the calculation and the multi-year projector. Synthetic."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.api.test_plan import sample  # noqa: F401  (fixture)


@pytest.fixture
def assets(partner: Any, sample: dict[str, Any]) -> Iterator[dict[str, Any]]:  # noqa: F811
    base = sample["base"]
    yield sample
    for a in partner.get(f"{base}/entities/{sample['entity']}/assets").json():
        partner.delete(f"{base}/assets/{a['id']}")
    partner.put(f"{base}/plans/{sample['plan']}/multiyear", {"years": 5})


def test_asset_classes_seeded(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    cls = {c["key"]: c for c in partner.get(f"{sample['base']}/asset-classes").json()}
    assert cls["furn_7"]["recovery_years"] == "7" and cls["nonres_39"]["convention"] == "MM"
    assert all(c["authority"] and c["verified"] is False for c in cls.values())


def test_asset_crud_and_validation(partner: Any, assets: dict[str, Any]) -> None:
    base, eid = assets["base"], assets["entity"]
    r = partner.post(
        f"{base}/entities/{eid}/assets",
        {"description": "Delivery van", "class_key": "comp_5", "cost": "40000.00",
         "placed_in_service": "2026-04-01", "sec179": "10000"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    bad = partner.post(
        f"{base}/entities/{eid}/assets",
        {"description": "Office building", "class_key": "nonres_39", "cost": "500000",
         "placed_in_service": "2026-01-10", "sec179": "1000"},
    )  # fmt: skip
    assert bad.status_code == 422 and "Sec. 179" in bad.json()["detail"]
    up = partner.patch(f"{base}/assets/{aid}", {"bonus_pct": "40", "description": "Van 1"})
    assert up.status_code == 200 and up.json()["bonus_pct"] == "40"
    up = partner.patch(f"{base}/assets/{aid}", {"clear_bonus_pct": True})
    assert up.json()["bonus_pct"] is None
    early = partner.patch(f"{base}/assets/{aid}", {"disposed_on": "2025-01-01"})
    assert early.status_code == 422
    assert len(partner.get(f"{base}/entities/{eid}/assets").json()) == 1
    assert partner.delete(f"{base}/assets/{aid}").status_code == 204


def test_viewer_cannot_add_asset(make_user: Any, assets: dict[str, Any]) -> None:
    viewer = make_user("Viewer")
    r = viewer.post(
        f"{assets['base']}/entities/{assets['entity']}/assets",
        {"description": "X", "class_key": "furn_7", "cost": "1", "placed_in_service": "2026-01-01"},
    )
    assert r.status_code in (403, 404)


def test_import_all_or_nothing(partner: Any, assets: dict[str, Any]) -> None:
    base, eid = assets["base"], assets["entity"]
    url = f"{base}/entities/{eid}/assets/import"
    bad = 'Description,Class,Cost,Placed in service\nDesk,7,"$2,500.00",03/15/2026\nX,99,1,2026-01-01\n'
    r = partner.post(url, {"csv": bad})
    assert r.status_code == 422 and "Row 3" in r.json()["detail"]["errors"][0]
    assert partner.get(f"{base}/entities/{eid}/assets").json() == []
    good = (
        "Description,Class,Cost,Placed in service,Section 179,Bonus %\n"
        'Desk,7,"$2,500.00",03/15/2026,,\n'
        "Building,Nonresidential real property,390000,2026-01-15,,\n"
        "Server,comp_5,10000,2026-02-01,,0\n"
    )
    r = partner.post(url, {"csv": good})
    assert r.status_code == 200 and r.json()["imported"] == 3
    rows = {a["description"]: a for a in partner.get(f"{base}/entities/{eid}/assets").json()}
    assert rows["Desk"]["class_key"] == "furn_7" and rows["Desk"]["cost"] == "2500.00"
    assert rows["Building"]["class_key"] == "nonres_39"


def test_schedule_and_calc_use_register(partner: Any, assets: dict[str, Any]) -> None:
    base, eid, pid = assets["base"], assets["entity"], assets["plan"]
    partner.post(
        f"{base}/entities/{eid}/assets",
        {"description": "Machine", "class_key": "furn_7", "cost": "70000",
         "placed_in_service": "2026-05-01", "bonus_elect_out": True},
    )  # fmt: skip
    s = partner.get(f"{base}/plans/{pid}/fixed-assets?years=3").json()
    ent = next(e for e in s["entities"] if e["entity_id"] == eid)
    y = ent["years"]
    assert y["2026"]["regular"] == "10000.00"  # 70,000 x 14.2857%
    assert y["2027"]["regular"] == "17142.86"
    assert "2027" in s["notes"][0]
    r = partner.post(f"{base}/plans/{pid}/calculate")
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert res["depreciation"][eid]["total"] == "10000.00"
    e = next(x for x in res["entities"] if x["entity_id"] == eid)
    keys = {t["key"].rsplit(".", 1)[-1] for t in e["trace"]}
    assert "depreciation_adjustment" in keys


def test_basis_in_results(partner: Any, assets: dict[str, Any]) -> None:
    base, pid, eid, tid = assets["base"], assets["plan"], assets["entity"], assets["taxpayer"]
    url = f"{base}/plans/{pid}/inputs"
    body = {"scope": "owner", "taxpayer_id": tid, "entity_id": eid}
    for k, v in (("beginning_basis", "50000"), ("distributions", "20000")):
        r = partner.put(url, {"values": [body | {"key": k, "amount": v}]})
        assert r.status_code == 200, r.text
    res = partner.post(f"{base}/plans/{pid}/calculate").json()["results"]
    b = next(x for x in res["basis"] if x["entity_id"] == eid)
    assert Decimal(b["beginning_stock"]) == 50000 and Decimal(b["distributions"]) == 20000
    assert Decimal(b["ending_stock"]) == Decimal(50000) + Decimal(b["income_increases"]) - Decimal(
        20000
    ) - Decimal(b["nondeductible"])
    for k in ("beginning_basis", "distributions"):
        partner.put(url, {"values": [body | {"key": k, "amount": None}]})


def test_multiyear_settings_and_exit(partner: Any, assets: dict[str, Any]) -> None:
    base, pid, eid = assets["base"], assets["plan"], assets["entity"]
    g = partner.get(f"{base}/plans/{pid}/multiyear").json()
    assert g["settings"]["years"] == 5 and g["result"] is None
    bad = partner.put(
        f"{base}/plans/{pid}/multiyear",
        {"years": 5, "exit": {"enabled": True, "year": 2035, "entity_id": eid}},
    )
    assert bad.status_code == 422
    settings = {
        "years": 5,
        "growth": [{"revenue_pct": "5", "expense_pct": "3", "wage_pct": "2"}] * 4,
        "rate_index_pct": "2",
        "exit": {"enabled": True, "year": 2028, "entity_id": eid, "kind": "stock",
                 "price": "2000000", "selling_costs": "60000"},
    }  # fmt: skip
    r = partner.put(f"{base}/plans/{pid}/multiyear", settings)
    assert r.status_code == 200, r.text
    r = partner.post(f"{base}/plans/{pid}/multiyear/run")
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert [y["tax_year"] for y in res["years"]] == [2026, 2027, 2028, 2029, 2030]
    assert res["exit"]["year"] == 2028 and res["exit"]["owners"]
    ow = res["exit"]["owners"][0]
    assert Decimal(ow["proceeds"]) == Decimal("1940000.00")
    assert Decimal(ow["tax_on_exit"]) > 0
    e29 = next(e for e in res["years"][3]["entities"] if e["entity_id"] == eid)
    assert Decimal(e29["ordinary_business_income"]) == 0
    b29 = next(e for e in res["baseline"][3]["entities"] if e["entity_id"] == eid)
    assert Decimal(b29["ordinary_business_income"]) > 0
    assert any("2027 uses 2026" in n for n in res["notes"])
    again = partner.get(f"{base}/plans/{pid}/multiyear").json()
    assert again["result"]["total_tax"] == res["total_tax"]
