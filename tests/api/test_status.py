"""Plan step status drives the UI step rail and enforces the step order."""

from typing import Any


def _sample(partner: Any) -> tuple[str, str]:
    t = next(x for x in partner.get("/tenants").json() if x["name"] == "Sample Holdings Group")
    base = f"/t/{t['id']}"
    plan = partner.get(f"{base}/plans").json()[0]
    return base, plan["id"]


def _steps(s: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["key"]: x for x in s["steps"]}


def test_sample_status_through_calculation(partner: Any) -> None:
    base, pid = _sample(partner)
    url = f"{base}/plans/{pid}/status"
    s = partner.get(url).json()
    keys = [x["key"] for x in s["steps"]]
    assert keys == ["setup", "books", "mapping", "projections", "results", "deliverable"]
    st = _steps(s)
    assert st["setup"]["state"] == "complete"
    assert st["books"]["state"] == "complete"
    assert st["mapping"]["state"] == "complete"
    assert s["entities"][0]["ownership_pct"] == "100"

    partner.post(f"{base}/plans/{pid}/calculate")
    st = _steps(partner.get(url).json())
    assert st["results"]["state"] == "complete"
    assert st["projections"]["state"] == "complete"
    assert st["deliverable"]["state"] in ("not_started", "attention", "complete", "in_progress")


def test_input_change_makes_results_stale(partner: Any) -> None:
    base, pid = _sample(partner)
    partner.post(f"{base}/plans/{pid}/calculate")
    tp = partner.get(f"{base}/taxpayers").json()[0]
    adj = partner.post(
        f"{base}/plans/{pid}/adjustments",
        {"target_kind": "w2_wages", "taxpayer_id": tp["id"], "amount": "1000.00", "reason": "Test"},
    ).json()
    s = partner.get(f"{base}/plans/{pid}/status").json()
    assert _steps(s)["results"]["state"] == "attention"
    assert s["calculation_current"] is False
    assert _steps(s)["deliverable"]["state"] == "locked"
    partner.delete(f"{base}/plans/{pid}/adjustments/{adj['id']}")


def test_new_workspace_gates_later_steps(make_user: Any) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Status Group"}).json()
    base = f"/t/{t['id']}"
    e = m.post(f"{base}/entities", {"legal_name": "New Co LLC", "fye_month": 12}).json()
    plan = m.post(f"{base}/plans", {"tax_year": 2026, "ytd_period_end": "2026-11-30"}).json()
    s = m.get(f"{base}/plans/{plan['id']}/status").json()
    st = _steps(s)
    assert st["setup"]["state"] == "attention"
    assert any("owner" in b for b in st["setup"]["blockers"])
    assert any("connect QuickBooks" in b for b in st["setup"]["blockers"])
    assert all(st[k]["state"] == "locked" for k in ("books", "mapping", "results", "deliverable"))
    assert s["current_step"] == "setup"
    assert s["entities"][0]["id"] == e["id"]


def test_ownership_can_be_removed_and_readded(make_user: Any) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Owner Fix Group"}).json()
    base = f"/t/{t['id']}"
    e = m.post(f"{base}/entities", {"legal_name": "Fix Co LLC", "fye_month": 12}).json()
    tp = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner A", "type": "individual", "filing_status": "single"},
    ).json()
    o = m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "60"},
    ).json()
    assert m.delete(f"{base}/ownership/{o['id']}").status_code == 204
    r = m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    )
    assert r.status_code == 201
    v = make_user("Viewer")
    m.post(f"{base}/members", {"email": v.email, "plan_role": "viewer"})
    assert v.delete(f"{base}/ownership/{r.json()['id']}").status_code == 403
