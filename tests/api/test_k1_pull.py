"""A family plan takes a company's figures from the company's own business tax plan.
All names and amounts are synthetic."""

from typing import Any

from tests.api.test_tb_entry import ROWS, _steps


def test_family_plan_uses_company_plan(make_user: Any) -> None:
    m = make_user("Manager")
    fam = m.post("/tenants", {"name": "K1 Pull Family"}).json()["id"]
    fbase = f"/t/{fam}"
    e = m.post(
        f"{fbase}/entities",
        {"legal_name": "Pull Through LLC", "fye_month": 12, "books_source": "import"},
    ).json()
    tp = m.post(
        f"{fbase}/taxpayers",
        {"display_name": "Owner K", "type": "individual", "filing_status": "single"},
    ).json()
    m.post(
        f"{fbase}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    )
    fplan = m.post(f"{fbase}/plans", {"tax_year": 2026, "ytd_period_end": "2026-11-30"}).json()
    fp = f"{fbase}/plans/{fplan['id']}"
    st = _steps(m.get(f"{fp}/status").json())
    assert any("import the trial balance" in b for b in st["books"]["blockers"])

    # The company team builds its own return projection.
    cbase = f"/t/{e['company_id']}"
    cplan = m.post(f"{cbase}/plans", {"tax_year": 2026, "ytd_period_end": "2026-10-31"}).json()
    cp = f"{cbase}/plans/{cplan['id']}"
    b = m.post(
        f"{cp}/entities/{e['id']}/tb", {"source": "import", "file_name": "tb.csv", "rows": ROWS}
    ).json()
    m.post(f"{cbase}/entities/{e['id']}/accounts/accept-suggestions", {"accept_suggestions": True})
    assert m.post(f"{cbase}/batches/{b['id']}/commit").status_code == 200

    # The family plan now takes the company's books and projections.
    status = m.get(f"{fp}/status").json()
    row = next(r for r in status["entities"] if r["id"] == e["id"])
    assert row["company_plan"]["plan_id"] == cplan["id"]
    assert row["company_plan"]["ytd_period_end"] == "2026-10-31"
    st = _steps(status)
    assert st["books"]["state"] == "complete" and st["mapping"]["state"] == "complete"
    grid = m.get(f"{fp}/entities/{e['id']}/projections").json()
    assert grid["source_plan"]["plan_id"] == cplan["id"]
    own = m.get(f"{cp}/entities/{e['id']}/projections").json()
    assert grid["rows"] == own["rows"] and own["source_plan"] is None
    r = m.put(f"{fp}/entities/{e['id']}/projections/EXP_RENT", {"method": "hold_at_py"})
    assert r.status_code == 409 and "own business tax plan" in r.json()["detail"]
    adj = {
        "target_kind": "projection",
        "entity_id": e["id"],
        "tax_category_code": "EXP_RENT",
        "amount": "100.00",
        "reason": "Test",
    }
    assert m.post(f"{fp}/adjustments", adj).status_code == 409
    # A change in the company plan flows to the family calculation.
    assert m.post(f"{fp}/calculate").status_code in (200, 202)
    m.put(f"{cp}/entities/{e['id']}/projections/EXP_RENT", {"method": "hold_at_py"})
    assert m.get(f"{fp}/status").json()["calculation_current"] is False
