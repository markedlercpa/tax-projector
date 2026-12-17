"""Edit and delete across the workspace. All names and amounts are synthetic."""

from decimal import Decimal
from typing import Any

import pytest

from tests.api.test_tb_entry import ROWS


@pytest.fixture
def ws(make_user: Any) -> dict[str, Any]:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Edit Test Group"}).json()
    base = f"/t/{t['id']}"
    e = m.post(
        f"{base}/entities",
        {"legal_name": "Edit Co LLC", "fye_month": 12, "books_source": "manual"},
    ).json()
    tp = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner A", "type": "individual", "filing_status": "single"},
    ).json()
    o = m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    ).json()
    plan = m.post(f"{base}/plans", {"tax_year": 2026, "ytd_period_end": "2026-11-30"}).json()
    pbase = f"{base}/plans/{plan['id']}"
    return {"m": m, "base": base, "t": t, "e": e, "tp": tp, "o": o, "plan": plan, "pbase": pbase}


def _load_and_commit(ws: dict[str, Any]) -> str:
    m, base = ws["m"], ws["base"]
    b = m.post(f"{ws['pbase']}/entities/{ws['e']['id']}/tb", {"source": "manual", "rows": ROWS})
    assert b.status_code == 201, b.text
    m.post(
        f"{base}/entities/{ws['e']['id']}/accounts/accept-suggestions", {"accept_suggestions": True}
    )
    bid = b.json()["id"]
    assert m.post(f"{base}/batches/{bid}/commit").status_code == 200
    return str(bid)


def test_edit_entity_fields(ws: dict[str, Any]) -> None:
    m, url = ws["m"], f"{ws['base']}/entities/{ws['e']['id']}"
    r = m.patch(url, json={"legal_name": " Renamed LLC ", "ein": "12-3456789"})
    assert r.status_code == 200
    assert r.json()["legal_name"] == "Renamed LLC" and r.json()["ein_on_file"] is True
    assert m.patch(url, json={"ein": ""}).json()["ein_on_file"] is False
    assert m.patch(url, json={"ein": "123"}).status_code == 422
    # A November YTD end does not fit a fiscal year ending in June 2026.
    bad = m.patch(url, json={"fye_month": 6})
    assert bad.status_code == 422 and "2026 plan" in bad.text


def test_edit_owner_and_share(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]
    r = m.patch(
        f"{base}/taxpayers/{ws['tp']['id']}",
        json={"display_name": "Owner B", "filing_status": "mfj"},
    )
    assert r.json()["display_name"] == "Owner B" and r.json()["filing_status"] == "mfj"
    url = f"{base}/ownership/{ws['o']['id']}"
    assert Decimal(m.patch(url, json={"profit_pct": "60"}).json()["profit_pct"]) == 60
    tp2 = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner C", "type": "individual", "filing_status": "single"},
    ).json()
    m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp2["id"], "owned_entity_id": ws["e"]["id"], "profit_pct": "40"},
    )
    over = m.patch(url, json={"profit_pct": "61"})
    assert over.status_code == 422 and "exceed 100%" in over.text


def test_delete_owner_removes_shares(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]
    assert m.delete(f"{base}/taxpayers/{ws['tp']['id']}").status_code == 204
    assert m.get(f"{base}/taxpayers").json() == []
    assert m.get(f"{base}/ownership").json() == []
    acts = [a["action"] for a in m.get(f"{base}/activity").json()]
    assert "taxpayer.delete" in acts


def test_member_role_change(ws: dict[str, Any], make_user: Any) -> None:
    m, base = ws["m"], ws["base"]
    v = make_user("Preparer")
    mem = m.post(f"{base}/members", {"email": v.email, "plan_role": "viewer"}).json()
    r = m.patch(f"{base}/members/{mem['id']}", json={"plan_role": "preparer"})
    assert r.status_code == 200 and r.json()["plan_role"] == "preparer"
    assert v.patch(f"{base}/members/{mem['id']}", json={"plan_role": "partner"}).status_code == 403


def test_discard_uncommitted_batch(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]
    bid = _load_and_commit(ws)
    assert m.delete(f"{base}/batches/{bid}").status_code == 409
    b2 = m.post(f"{ws['pbase']}/entities/{ws['e']['id']}/tb", {"source": "manual", "rows": ROWS})
    assert m.delete(f"{base}/batches/{b2.json()['id']}").status_code == 204
    assert [b["id"] for b in m.get(f"{ws['pbase']}/batches").json()] == [bid]


def test_plan_date_change_requires_new_books(ws: dict[str, Any]) -> None:
    m, pbase = ws["m"], ws["pbase"]
    _load_and_commit(ws)
    steps = {s["key"]: s for s in m.get(f"{pbase}/status").json()["steps"]}
    assert steps["books"]["state"] == "complete"
    r = m.patch(pbase, json={"ytd_period_end": "2026-10-31", "basis": "Cash"})
    assert r.status_code == 200 and r.json()["basis"] == "Cash"
    s = m.get(f"{pbase}/status").json()
    steps = {x["key"]: x for x in s["steps"]}
    assert any("earlier date" in b for b in steps["books"]["blockers"])
    assert s["entities"][0]["outdated_batches"] == 1
    grid = m.get(f"{pbase}/entities/{ws['e']['id']}/projections").json()
    assert grid["rows"] == []  # old books no longer drive projections
    assert m.patch(pbase, json={"ytd_period_end": "2026-12-31"}).status_code == 422


def test_override_edit(ws: dict[str, Any]) -> None:
    m, pbase = ws["m"], ws["pbase"]
    a = m.post(
        f"{pbase}/adjustments",
        {
            "target_kind": "w2_wages",
            "taxpayer_id": ws["tp"]["id"],
            "amount": "1000.00",
            "reason": "Bonus",
        },
    ).json()
    r = m.patch(f"{pbase}/adjustments/{a['id']}", json={"amount": "2500.00", "reason": "Raise"})
    assert r.status_code == 200
    assert (r.json()["amount"], r.json()["reason"]) == ("2500.00", "Raise")
    assert m.patch(f"{pbase}/adjustments/{a['id']}", json={"reason": " "}).status_code == 422


def test_delete_plan_and_entity(ws: dict[str, Any]) -> None:
    m, base, pbase = ws["m"], ws["base"], ws["pbase"]
    _load_and_commit(ws)
    assert m.post(f"{pbase}/calculate").status_code == 200
    assert m.delete(pbase).status_code == 204
    assert m.get(f"{base}/plans").json() == []
    assert m.delete(f"{base}/entities/{ws['e']['id']}").status_code == 204
    assert m.get(f"{base}/entities").json() == []
    assert m.get(f"{base}/ownership").json() == []
    acts = [a["action"] for a in m.get(f"{base}/activity").json()]
    assert {"plan.delete", "entity.delete"} <= set(acts)


def test_archive_client(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]
    r = m.patch(base, json={"status": "archived"})
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert m.patch(base, json={"status": "deleted"}).status_code == 422
    m.patch(base, json={"status": "active"})


def test_viewer_cannot_edit_or_delete(ws: dict[str, Any], make_user: Any) -> None:
    m, base, pbase = ws["m"], ws["base"], ws["pbase"]
    v = make_user("Viewer")
    m.post(f"{base}/members", {"email": v.email, "plan_role": "viewer"})
    assert v.patch(f"{base}/entities/{ws['e']['id']}", json={"legal_name": "X"}).status_code == 403
    assert v.delete(f"{base}/entities/{ws['e']['id']}").status_code == 403
    assert v.delete(f"{base}/taxpayers/{ws['tp']['id']}").status_code == 403
    assert v.patch(f"{base}/ownership/{ws['o']['id']}", json={"profit_pct": "5"}).status_code == 403
    assert v.delete(pbase).status_code == 403
    assert v.patch(pbase, json={"basis": "Cash"}).status_code == 403
