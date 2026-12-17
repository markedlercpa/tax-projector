"""Trial balances for entities without QuickBooks: file import and manual entry.
All names and amounts are synthetic."""

from typing import Any

import pytest


def _row(name: str, acct_type: str, side: str, fye: str, py: str, cy: str) -> dict[str, Any]:
    def amt(v: str) -> dict[str, str]:
        return {"debit": v, "credit": ""} if side == "D" else {"debit": "", "credit": v}

    return {
        "account": name,
        "acct_type": acct_type,
        "py_fye": amt(fye),
        "py_ytd": amt(py),
        "cy_ytd": amt(cy),
    }


ROWS = [
    _row("Operating Cash", "Bank", "D", "180,000.00", "165000", "200000"),
    _row("Rent Expense", "Expense", "D", "120000", "110000", "110000"),
    _row("Sales", "Income", "C", "300000", "275000", "310000"),
]


@pytest.fixture
def ws(make_user: Any) -> dict[str, Any]:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Import Test Group"}).json()
    base = f"/t/{t['id']}"
    e = m.post(
        f"{base}/entities",
        {"legal_name": "Ledger Co LLC", "fye_month": 12, "books_source": "import"},
    ).json()
    tp = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner A", "type": "individual", "filing_status": "single"},
    ).json()
    m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    )
    plan = m.post(f"{base}/plans", {"tax_year": 2026, "ytd_period_end": "2026-11-30"}).json()
    pbase = f"{base}/plans/{plan['id']}"
    return {
        "m": m,
        "base": base,
        "entity": e,
        "plan": plan,
        "pbase": pbase,
        "tb": f"{pbase}/entities/{e['id']}/tb",
    }


def _steps(s: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["key"]: x for x in s["steps"]}


def test_import_flows_to_projections(ws: dict[str, Any]) -> None:
    m, base, pbase = ws["m"], ws["base"], ws["pbase"]
    assert ws["entity"]["books_source"] == "import"
    st = _steps(m.get(f"{pbase}/status").json())
    assert st["setup"]["state"] == "complete"  # no QuickBooks needed
    assert any("import the trial balance" in b for b in st["books"]["blockers"])

    r = m.post(ws["tb"], {"source": "import", "file_name": "tb.csv", "rows": ROWS})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["source"] == "import" and b["status"] == "pulled" and b["row_count"] == 9
    detail = m.get(f"{base}/batches/{b['id']}").json()
    assert all(c["balanced"] for c in detail["checks"])
    assert detail["checks"][0]["debits"] == "300000.00"

    accts = {a["name"]: a for a in m.get(f"{base}/entities/{ws['entity']['id']}/accounts").json()}
    assert accts["Rent Expense"]["suggested_category_code"] == "EXP_RENT"
    assert accts["Sales"]["suggested_category_code"] == "INC_GROSS_RECEIPTS"
    m.post(
        f"{base}/entities/{ws['entity']['id']}/accounts/accept-suggestions",
        {"accept_suggestions": True},
    )
    assert m.post(f"{base}/batches/{b['id']}/commit").status_code == 200

    st = _steps(m.get(f"{pbase}/status").json())
    assert st["books"]["state"] == "complete" and st["mapping"]["state"] == "complete"
    grid = m.get(f"{pbase}/entities/{ws['entity']['id']}/projections").json()
    sales = next(x for x in grid["rows"] if x["tax_category_code"] == "INC_GROSS_RECEIPTS")
    assert (sales["py_actual"], sales["py_ytd"], sales["cy_ytd"]) == (
        "300000.00",
        "275000.00",
        "310000.00",
    )

    # A second upload reuses the accounts, so mappings carry over.
    r = m.post(ws["tb"], {"source": "manual", "rows": ROWS})
    assert r.status_code == 201
    detail = m.get(f"{base}/batches/{r.json()['id']}").json()
    assert detail["unmapped_count"] == 0 and detail["source"] == "manual"


def test_out_of_balance_cannot_commit(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]
    rows = [*ROWS[:2], _row("Sales", "Income", "C", "299000", "275000", "310000")]
    b = m.post(ws["tb"], {"source": "manual", "rows": rows}).json()
    detail = m.get(f"{base}/batches/{b['id']}").json()
    assert detail["checks"][0]["balanced"] is False
    assert detail["checks"][0]["difference"] == "1000.00"
    m.post(
        f"{base}/entities/{ws['entity']['id']}/accounts/accept-suggestions",
        {"accept_suggestions": True},
    )
    r = m.post(f"{base}/batches/{b['id']}/commit")
    assert r.status_code == 409 and "does not balance" in r.text


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([ROWS[0], {**ROWS[0], "account": " operating  cash "}], "more than once"),
        ([{**ROWS[0], "acct_type": "Widgets"}], "not recognized"),
        ([{**ROWS[0], "py_fye": {"debit": "-5", "credit": ""}}], "positive"),
        ([{**ROWS[0], "py_fye": {"debit": "1.005", "credit": ""}}], "2 decimals"),
        ([_row("Empty", "", "D", "", "", "")], "at least one amount"),
    ],
)
def test_bad_rows_rejected(ws: dict[str, Any], rows: list[Any], message: str) -> None:
    r = ws["m"].post(ws["tb"], {"source": "import", "rows": rows})
    assert r.status_code == 422 and message in r.text


def test_source_rules(ws: dict[str, Any], make_user: Any) -> None:
    m, base, pbase, e = ws["m"], ws["base"], ws["pbase"], ws["entity"]
    assert m.post(f"{pbase}/entities/{e['id']}/pull").status_code == 409
    upd = m.patch(f"{base}/entities/{e['id']}", json={"books_source": "qbo"})
    assert upd.status_code == 200 and upd.json()["books_source"] == "qbo"
    assert m.post(ws["tb"], {"source": "manual", "rows": ROWS}).status_code == 409
    st = _steps(m.get(f"{pbase}/status").json())
    assert any("connect QuickBooks" in b for b in st["setup"]["blockers"])
    assert m.patch(f"{base}/entities/{e['id']}", json={"books_source": "csv"}).status_code == 422
    assert m.patch(f"{base}/entities/{e['id']}", json={}).status_code == 422
    m.patch(f"{base}/entities/{e['id']}", json={"books_source": "manual"})

    v = make_user("Viewer")
    m.post(f"{base}/members", {"email": v.email, "plan_role": "viewer"})
    assert v.post(ws["tb"], {"source": "manual", "rows": ROWS}).status_code == 403
    assert v.patch(f"{base}/entities/{e['id']}", json={"books_source": "import"}).status_code == 403
