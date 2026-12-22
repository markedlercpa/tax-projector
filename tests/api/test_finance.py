"""Accounting and finance section: monthly books, close checklist, scorecard, 13-week cash,
rolling QofE and the reports. Synthetic numbers only."""

import secrets
from typing import Any

from tests.api.conftest import connect_qbo


def tb_csv(cash: int, ar: int, ap: int, sales: int, rent: int) -> str:
    """Year-to-date trial balance; equity is the balancing figure (fixed at 50,000)."""
    equity = cash + ar + rent - ap - sales
    return (
        "Account,Type,Debit,Credit\n"
        f"Operating Checking,Bank,{cash},\n"
        f"Accounts Receivable,Accounts Receivable,{ar},\n"
        f"Accounts Payable,Accounts Payable,,{ap}\n"
        f"Owner Equity,Equity,,{equity}\n"
        f"Sales,Income,,{sales}\n"
        f"Rent,Expense,{rent},\n"
    )


def load_quarter(user: Any, base: str, eid: str) -> None:
    # Equity stays 50,000: cash + ar + rent - ap - sales = 50,000 each month.
    months = [
        ("2026-01-31", tb_csv(60000, 10000, 5000, 20000, 5000)),
        ("2026-02-28", tb_csv(68000, 12000, 6000, 34000, 10000)),
        ("2026-03-31", tb_csv(75000, 15000, 4000, 51000, 15000)),
    ]
    for end, csv in months:
        r = user.post(f"{base}/finance/entities/{eid}/balances", {"period_end": end, "csv": csv})
        assert r.status_code == 201, r.text


def test_books_statements_and_validation(partner: Any, workspace: dict[str, Any]) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    load_quarter(partner, base, eid)
    bad = "Account,Type,Debit,Credit\nOperating Checking,Bank,100,\nSales,Income,,90\n"
    r = partner.post(
        f"{base}/finance/entities/{eid}/balances", {"period_end": "2026-04-30", "csv": bad}
    )
    assert r.status_code == 422 and "does not balance" in r.json()["detail"]["errors"][0]
    r = partner.post(
        f"{base}/finance/entities/{eid}/balances", {"period_end": "2026-04-15", "csv": bad}
    )
    assert r.status_code == 422  # not a month end
    ov = partner.get(f"{base}/finance/entities/{eid}").json()
    assert [p["period_end"] for p in ov["periods"]] == ["2026-01-31", "2026-02-28", "2026-03-31"]
    st = partner.get(f"{base}/finance/entities/{eid}/statements?end=2026-03-31&months=3").json()
    mar = st["periods"][-1]["summary"]
    assert mar["revenue"] == "17000.00" and mar["net_income"] == "12000.00"
    assert st["periods"][-1]["out_of_balance"] == "0.00"
    assert len(st["cash_flows"]) == 2
    accts = partner.get(f"{base}/finance/entities/{eid}/accounts").json()
    rent = next(a for a in accts if a["name"] == "Rent")
    assert rent["group"] == "opex"
    r = partner.patch(f"{base}/finance/entities/{eid}/accounts/{rent['id']}", {"fin_group": "cogs"})
    assert r.status_code == 200
    st = partner.get(f"{base}/finance/entities/{eid}/statements?end=2026-03-31&months=1").json()
    assert st["periods"][-1]["summary"]["cogs"] == "5000.00"
    partner.patch(f"{base}/finance/entities/{eid}/accounts/{rent['id']}", {"fin_group": None})


def test_close_workflow(partner: Any, make_user: Any, workspace: dict[str, Any]) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    load_quarter(partner, base, eid)
    r = partner.post(f"{base}/finance/entities/{eid}/close", {"period_end": "2026-03-31"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["counts"]["total"] == 21
    assert c["checks"]["bs_balanced"]["status"] == "pass"
    assert c["checks"]["ar_ties"]["status"] == "na"
    dup = partner.post(f"{base}/finance/entities/{eid}/close", {"period_end": "2026-03-31"})
    assert dup.status_code == 409
    t0 = c["tasks"][0]
    assert t0["due_date"] == "2026-04-01"
    url = f"{base}/finance/close-tasks/{t0['id']}"
    assert partner.patch(url, {"assignee": "staff@example.test"}).status_code == 200
    assert partner.post(f"{url}/action", {"action": "prepare"}).status_code == 200
    r = partner.post(f"{url}/action", {"action": "review"})
    assert r.status_code == 409 and "other than the preparer" in r.json()["detail"]
    reviewer = make_user("Partner", email=f"rev-{secrets.token_hex(3)}@example.test")
    r = reviewer.post(f"{url}/action", {"action": "review"})
    assert r.status_code == 200
    lock = partner.post(f"{base}/finance/close/{c['id']}/lock")
    assert lock.status_code == 409 and lock.json()["detail"]["errors"]
    for t in r.json()["tasks"][1:]:
        partner.post(f"{base}/finance/close-tasks/{t['id']}/action", {"action": "na"})
    lock = partner.post(f"{base}/finance/close/{c['id']}/lock")
    assert lock.status_code == 200 and lock.json()["status"] == "closed"
    assert partner.patch(url, {"notes": "late"}).status_code == 409
    assert partner.post(f"{base}/finance/close/{c['id']}/reopen").json()["status"] == "open"
    nxt = partner.post(f"{base}/finance/entities/{eid}/close", {"period_end": "2026-04-30"})
    assert nxt.json()["tasks"][0]["assignee"] == "staff@example.test"
    assert nxt.json()["tasks"][0]["status"] == "open"
    viewer = make_user("Viewer")
    r = viewer.post(f"{base}/finance/close-tasks/{t0['id']}/action", {"action": "start"})
    assert r.status_code in (403, 404)


def test_scorecard(partner: Any, workspace: dict[str, Any]) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    load_quarter(partner, base, eid)
    keys = {m["key"] for m in partner.get(f"{base}/finance/metrics").json()}
    assert {"revenue", "dso", "ebitda_margin", "runway"} <= keys
    r = partner.post(
        f"{base}/finance/measurables",
        {"title": "Monthly revenue", "owner": "CEO", "entity_id": eid, "source": "auto",
         "metric_key": "revenue", "goal": "15000", "grain": "monthly"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    bad = partner.post(
        f"{base}/finance/measurables",
        {"title": "X", "source": "auto", "metric_key": "nope", "entity_id": eid},
    )
    assert bad.status_code == 422
    m = partner.post(
        f"{base}/finance/measurables",
        {"title": "Sales calls", "owner": "Sales", "source": "manual", "goal": "20",
         "grain": "weekly"},
    ).json()  # fmt: skip
    put = partner.put(f"{base}/finance/measurables/{m['id']}/values/2026-03-27", {"value": "25"})
    assert put.status_code == 200
    sc = partner.get(f"{base}/finance/scorecard?grain=monthly&as_of=2026-03-31&periods=3").json()
    row = next(x for x in sc["rows"] if x["title"] == "Monthly revenue")
    assert [c["status"] for c in row["cells"]] == ["on", "off", "on"]
    assert row["unit"] == "usd"
    wk = partner.get(f"{base}/finance/scorecard?grain=weekly&as_of=2026-03-31&periods=4").json()
    calls = next(x for x in wk["rows"] if x["title"] == "Sales calls")
    assert calls["cells"][-1] == {"period_end": "2026-03-27", "value": "25.0000", "status": "on"}
    assert partner.delete(f"{base}/finance/measurables/{m['id']}").status_code == 204


def test_cash13(partner: Any, workspace: dict[str, Any]) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    load_quarter(partner, base, eid)
    cur = partner.get(f"{base}/finance/entities/{eid}/cash13").json()
    assert cur["model"]["settings"]["beg_cash"] == "75000.00"
    model = cur["model"]
    model["settings"].update({"as_of": "2026-04-01", "min_cash": "70000"})
    model["lines"] = [
        {"id": "pay", "category": "Payroll", "amount": "-8000", "sched": {"type": "semimonthly"}}
    ]
    r = partner.put(f"{base}/finance/entities/{eid}/cash13", {"model": model})
    assert r.status_code == 200, r.text
    r = partner.put(
        f"{base}/finance/entities/{eid}/cash13/sources",
        {"as_of": "2026-03-31",
         "ar": [{"name": "Cust A", "amount": "15000", "due": "2026-04-15"}],
         "ap": [{"name": "Vendor", "amount": "4000", "due": "2026-04-10"}]},
    )  # fmt: skip
    assert r.status_code == 200, r.text
    s = r.json()["forecast"]["summary"]
    assert s["total_receipts"] == "15000.00"
    assert s["first_breach_week"] is not None
    bad = partner.put(
        f"{base}/finance/entities/{eid}/cash13/sources", {"ar": [{"name": "", "amount": "x"}]}
    )
    assert bad.status_code == 422
    bad = partner.put(f"{base}/finance/entities/{eid}/cash13", {"model": {"settings": {}}})
    assert bad.status_code == 422


def test_qofe_and_reports(partner: Any, workspace: dict[str, Any]) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    load_quarter(partner, base, eid)
    url = f"{base}/finance/entities/{eid}/qofe"
    r = partner.post(
        f"{url}/adjustments",
        {"period_end": "2026-03-31", "category": "nonrecurring", "label": "Legal settlement",
         "amount": "3000", "support": "Invoice 55"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    q = partner.get(url).json()
    mar = q["result"]["months"][-1]
    assert mar["reported_ebitda"] == "12000.00" and mar["adjusted_ebitda"] == "15000.00"
    assert q["valuation"]["cases"]["base"]["multiple"] == "4"
    assert q["dscr"]["threshold"] == "1.25"
    s = partner.put(
        f"{url}/settings",
        {"valuation": {"multiple_low": "2", "multiple_base": "3", "multiple_high": "4"},
         "dscr": {"loan_amount": "100000", "loan_rate_pct": "0", "loan_years": "10"}},
    )  # fmt: skip
    assert s.status_code == 200, s.text
    assert s.json()["valuation"]["cases"]["low"]["multiple"] == "2"
    assert s.json()["dscr"]["new_debt_service"] == "10000.00"
    adj = q["adjustments"][0]["id"]
    assert partner.patch(f"{url}/adjustments/{adj}", {"amount": "1000"}).status_code == 200
    assert partner.get(url).json()["result"]["months"][-1]["adjusted_ebitda"] == "13000.00"
    assert partner.delete(f"{url}/adjustments/{adj}").status_code == 204

    rep = f"{base}/finance/entities/{eid}/reports"
    me = partner.get(f"{rep}/month-end?period_end=2026-03-31")
    assert me.status_code == 200 and me.json()["ytd"]["revenue"] == "51000.00"
    html = partner.get(f"{rep}/month-end.html?period_end=2026-03-31")
    assert html.status_code == 200 and "Month-End Financial Report" in html.text
    assert "\u2014" not in html.text
    assert partner.get(f"{rep}/month-end?period_end=2025-12-31").status_code == 404
    bp = partner.get(f"{rep}/board-pack?quarter_end=2026-03-31")
    assert bp.status_code == 200, bp.text
    assert bp.json()["quarter"]["revenue"] == "51000.00"
    assert partner.get(f"{rep}/board-pack?quarter_end=2026-02-28").status_code == 422
    h = partner.get(f"{rep}/board-pack.html?quarter_end=2026-03-31")
    assert h.status_code == 200 and "Quarterly Board Pack" in h.text


def test_qbo_pull_and_aging_ties(partner: Any, workspace: dict[str, Any], intuit: Any) -> None:
    base, eid = workspace["base"], workspace["entity"]["id"]
    connect_qbo(partner, workspace)
    r = partner.post(f"{base}/finance/entities/{eid}/pull", {"through": "2025-12-31", "months": 2})
    assert r.status_code == 202, r.text
    ov = partner.get(f"{base}/finance/entities/{eid}").json()
    assert ov["books"]["last_pull"]["status"] == "ok"
    assert [p["period_end"] for p in ov["periods"]] == ["2025-11-30", "2025-12-31"]
    assert not [x for x in intuit.requests if not x.startswith("GET") and "quickbooks" in x]
    cash = partner.get(f"{base}/finance/entities/{eid}/cash13").json()
    assert cash["sources"]["counts"] == {"ar": 2, "ap": 1, "billings": 0}
    assert cash["sources"]["totals"]["ar"] == "10000.00"
    c = partner.post(f"{base}/finance/entities/{eid}/close", {"period_end": "2025-12-31"}).json()
    assert c["checks"]["ar_ties"]["status"] == "fail"  # mock books carry no A/R
    assert "Do not plug" in c["checks"]["ar_ties"]["detail"]


def test_other_tenant_cannot_see(make_user: Any, workspace: dict[str, Any]) -> None:
    outsider = make_user("Preparer", email=f"out-{secrets.token_hex(3)}@example.test")
    r = outsider.get(f"{workspace['base']}/finance/entities/{workspace['entity']['id']}")
    assert r.status_code == 404
