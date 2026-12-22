"""Deals: sellside and buyside, deal-team-only access, workstreams. Synthetic data only."""

from decimal import Decimal
from typing import Any

from tests.api.test_finance import load_quarter


def _sell_deal(partner: Any, ws: dict[str, Any]) -> dict[str, Any]:
    r = partner.post(
        "/deals",
        {
            "name": "Project Sample Sale",
            "side": "sell",
            "family_ids": [ws["tenant"]["id"]],
            "target_company_id": ws["entity"]["company_id"],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_sell_deal_setup_and_stages(partner: Any, workspace: dict[str, Any]) -> None:
    d = _sell_deal(partner, workspace)
    assert d["side"] == "sell" and d["stage"] == "readiness"
    assert [s["key"] for s in d["stages"]][-1] == "close"
    assert d["target"]["company_id"] == workspace["entity"]["company_id"]
    assert not d["target"]["deal_only"]
    assert d["parties"][0]["role"] == "seller"
    base = f"/t/{d['id']}"
    assert partner.patch(f"{base}/deal", {"stage": "ioi"}).status_code == 422
    r = partner.patch(f"{base}/deal", {"stage": "cim", "terms": {"price": "1000000"}})
    assert r.status_code == 200 and r.json()["stage"] == "cim"
    assert partner.patch(f"{base}/deal", {"terms": {"price": "abc"}}).status_code == 422
    home = partner.get("/home").json()
    assert d["id"] in {x["id"] for x in home["deals"]}


def test_deal_visible_only_to_deal_team(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    fam = workspace["tenant"]["id"]
    family_mgr = make_user("Manager")
    r = partner.post(f"/t/{fam}/members", {"email": family_mgr.email, "plan_role": "manager"})
    assert r.status_code == 201
    d = _sell_deal(partner, workspace)
    # The family team does not see the deal, its name or its links.
    assert family_mgr.get(f"/t/{d['id']}/deal").status_code == 404
    assert d["id"] not in {t["id"] for t in family_mgr.get("/tenants").json()}
    assert family_mgr.get("/home").json()["deals"] == []
    # A deal team member sees the deal and reads the target, but not unrelated families.
    analyst = make_user("Preparer")
    r = partner.post(f"/t/{d['id']}/members", {"email": analyst.email, "plan_role": "preparer"})
    assert r.status_code == 201
    assert analyst.get(f"/t/{d['id']}/deal").status_code == 200
    assert analyst.get(f"/t/{fam}").status_code == 404
    other = partner.post("/tenants", {"name": "Unrelated Family"}).json()["id"]
    assert analyst.get(f"/t/{other}").status_code == 404
    # The deal analyst cannot add their own access to another record.
    r = analyst.post(f"/t/{d['id']}/deal/parties", {"record_id": other})
    assert r.status_code in (403, 404)


def test_buy_deal_target_promotion(partner: Any, workspace: dict[str, Any]) -> None:
    fam = workspace["tenant"]["id"]
    r = partner.post(
        "/deals",
        {
            "name": "Project Sample Buy",
            "side": "buy",
            "family_ids": [fam],
            "new_target": {"name": "Sample Target Co", "return_form": "1120-S"},
        },
    )
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["stage"] == "screening" and d["target"]["deal_only"]
    target = d["target"]["company_id"]
    # A deal-only target is not on the company list.
    assert target not in {c["id"] for c in partner.get("/home").json()["companies"]}
    # The deal team keeps the target's books through the deal.
    load_quarter(partner, f"/t/{d['id']}", d["target"]["entity_id"])
    q = partner.get(f"/t/{d['id']}/deal/qofe").json()
    assert q["result"] is not None
    base = f"/t/{d['id']}"
    assert partner.post(f"{base}/deal/promote").status_code == 409
    assert partner.patch(f"{base}/deal", {"status": "closed"}).status_code == 200
    r = partner.post(f"{base}/deal/promote")
    assert r.status_code == 200, r.text
    assert not r.json()["target"]["deal_only"]
    assert target in {c["id"] for c in partner.get(f"/t/{fam}/companies").json()}


def test_qofe_nwc_terms_and_snapshots(partner: Any, workspace: dict[str, Any]) -> None:
    d = _sell_deal(partner, workspace)
    base = f"/t/{d['id']}"
    load_quarter(partner, workspace["base"], workspace["entity"]["id"])
    r = partner.post(
        f"{base}/deal/adjustments",
        {
            "period_end": "2026-03-31",
            "category": "nonrecurring",
            "label": "One-time legal fee",
            "amount": "2500",
        },
    )
    assert r.status_code == 201, r.text
    partner.patch(
        f"{base}/deal",
        {
            "terms": {
                "price": "1000000",
                "seller_note": "100000",
                "escrow": "50000",
                "transaction_costs": "20000",
            },
            "nwc": {
                "peg_method": "manual",
                "peg": "20000",
                "closing_nwc": "26000",
                "collar": "1000",
            },
        },
    )
    q = partner.get(f"{base}/deal/qofe").json()
    assert {a["source"] for a in q["adjustments"]} == {"deal"}
    assert q["nwc"]["adjustment"] == "5000.00"
    t = q["terms"]
    # 1,000,000 - 100,000 note + 5,000 NWC - 20,000 costs - 50,000 escrow
    assert Decimal(t["cash_to_seller_at_close"]) == Decimal("835000.00")
    # The company's own QofE does not include the deal's adjustment.
    co = partner.get(
        f"{workspace['base']}/finance/entities/{workspace['entity']['id']}/qofe"
    ).json()
    assert co["adjustments"] == []
    s = partner.post(f"{base}/deal/snapshots", {"label": "LOI"}).json()
    snaps = partner.get(f"{base}/deal/snapshots").json()
    assert snaps[0]["id"] == s["id"] and snaps[0]["data"]["terms"] == t
    assert partner.delete(f"{base}/deal/snapshots/{s['id']}").status_code == 204


def test_requests_and_valuations(partner: Any, workspace: dict[str, Any]) -> None:
    d = _sell_deal(partner, workspace)
    base = f"/t/{d['id']}"
    r = partner.post(f"{base}/deal/requests/defaults")
    assert r.status_code == 201
    n = len(r.json()["requests"])
    assert n > 10
    again = partner.post(f"{base}/deal/requests/defaults").json()
    assert len(again["requests"]) == n
    rid = again["requests"][0]["id"]
    r = partner.patch(f"{base}/deal/requests/{rid}", {"status": "received"})
    assert r.json()["status"] == "received"
    assert partner.get(f"{base}/deal/requests").json()["counts"]["received"] == 1
    assert partner.delete(f"{base}/deal/requests/{rid}").status_code == 204
    v = partner.post(
        f"{base}/deal/valuations",
        {"as_of": "2026-06-30", "ebitda": "250000", "multiple": "4.5", "source": "Broker view"},
    )
    assert v.status_code == 201 and v.json()["enterprise_value"] == "1125000.00"
    bad = partner.post(f"{base}/deal/valuations", {"as_of": "2026-06-30"})
    assert bad.status_code == 422


def test_deal_routes_404_for_other_records(partner: Any, workspace: dict[str, Any]) -> None:
    """Deal routes on a family or company, or on another deal's rows, return 404."""
    fam = workspace["tenant"]["id"]
    assert partner.get(f"/t/{fam}/deal").status_code == 404
    d1 = _sell_deal(partner, workspace)
    d2 = _sell_deal(partner, workspace)
    r = partner.post(
        f"/t/{d1['id']}/deal/requests", {"category": "Tax", "request": "Returns"}
    ).json()
    assert (
        partner.patch(f"/t/{d2['id']}/deal/requests/{r['id']}", {"status": "reviewed"}).status_code
        == 404
    )
    assert partner.delete(f"/t/{d2['id']}/deal/requests/{r['id']}").status_code == 404


def test_seller_tax_model(partner: Any, workspace: dict[str, Any]) -> None:
    d = _sell_deal(partner, workspace)
    base = f"/t/{d['id']}"
    t = partner.get(f"{base}/deal/tax").json()
    assert t["results"] is None and t["plans"][0]["plan_id"] == workspace["plan"]["id"]
    partner.patch(
        f"{base}/deal",
        {"terms": {"price": "2000000"}, "tax_inputs": {"plan_id": workspace["plan"]["id"]}},
    )
    r = partner.get(f"{base}/deal/tax")
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert set(res) == {"asset", "stock"}
    assert res["stock"]["exit"] is not None


def test_set_target_later_and_current_structure(partner: Any, workspace: dict[str, Any]) -> None:
    fam = workspace["tenant"]["id"]
    d = partner.post(
        "/deals", {"name": "Project Later", "side": "sell", "family_ids": [fam]}
    ).json()
    base = f"/t/{d['id']}"
    assert d["target"] is None
    assert partner.get(f"{base}/entities").json() == []
    bad = partner.put(f"{base}/deal/target", {"new_target": {"name": "Nope"}})
    assert bad.status_code == 422
    r = partner.put(f"{base}/deal/target", {"company_id": workspace["entity"]["company_id"]})
    assert r.status_code == 200 and r.json()["target"]["name"] == "Test Op Co"
    assert (
        partner.put(
            f"{base}/deal/target", {"company_id": workspace["entity"]["company_id"]}
        ).status_code
        == 409
    )
    # Target books show only the target.
    assert [e["id"] for e in partner.get(f"{base}/entities").json()] == [workspace["entity"]["id"]]
    edges = partner.get(f"{base}/deal/structure/current").json()["edges"]
    assert edges == [{"owner": "Test Couple", "owned": "Test Op Co", "pct": "100.0000"}]
