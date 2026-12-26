"""Tax compliance workpapers: business return built from a year-end trial balance, and an
individual return with documents, a pre-calculation and a prep binder. Synthetic data only."""

import io
from decimal import Decimal
from typing import Any

import pytest


def _blank_pdf(pages: int = 1) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=612, height=792)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


TB = [
    ("Operating Cash", "Bank", "200000", ""),
    ("Equipment", "Fixed Asset", "50000", ""),
    ("Accumulated Depreciation", "Fixed Asset", "", "8333.33"),
    ("Term Loan", "Long Term Liability", "", "30000"),
    ("Common Stock", "Equity", "", "1000"),
    ("Shareholder Distributions", "Equity", "40000", ""),
    ("Retained Earnings", "Equity", "", "23000"),
    ("Sales", "Income", "", "500000"),
    ("Salaries", "Expense", "200000", ""),
    ("Rent", "Expense", "60000", ""),
    ("Meals", "Expense", "4000", ""),
    ("Depreciation Expense", "Expense", "8333.33", ""),
]
MAP = {
    "Sales": "INC_GROSS_RECEIPTS",
    "Salaries": "EXP_SALARIES",
    "Rent": "EXP_RENT",
    "Meals": "EXP_MEALS",
    "Depreciation Expense": "EXP_DEPRECIATION",
    "Shareholder Distributions": "BS_DISTRIBUTIONS",
}


@pytest.fixture
def ws(make_user: Any) -> dict[str, Any]:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Compliance Test Group"}).json()
    base = f"/t/{t['id']}"
    e = m.post(
        f"{base}/entities",
        {"legal_name": "Sample Ops Inc", "fye_month": 12, "return_form": "1120-S", "state": "MD"},
    ).json()
    tp = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner Sample", "filing_status": "single", "state": "MD"},
    ).json()
    m.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    )
    return {"m": m, "base": base, "cbase": f"/t/{e['company_id']}", "entity": e, "taxpayer": tp}


def _business(ws: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    m, base, e = ws["m"], ws["base"], ws["entity"]
    rows = [{"account": a, "acct_type": t, "debit": d, "credit": c} for a, t, d, c in TB]
    r = m.post(
        f"{base}/finance/entities/{e['id']}/balances",
        {"period_end": "2026-12-31", "rows": rows},
    )
    assert r.status_code == 201, r.text
    r = m.post(
        f"{base}/entities/{e['id']}/assets",
        {
            "description": "Shop equipment",
            "class_key": "furn_7",
            "cost": "50000",
            "placed_in_service": "2026-03-01",
            "bonus_pct": "0",
            "book_method": "sl",
            "book_life_months": 60,
        },
    )
    assert r.status_code == 201, r.text
    cbase = ws["cbase"]
    r = m.post(
        f"{cbase}/returns", {"subject_kind": "entity", "subject_id": e["id"], "tax_year": 2026}
    )
    assert r.status_code == 201, r.text
    ret = r.json()
    assert ret["return_form"] == "1120-S" and ret["period_end"] == "2026-12-31"
    assert ret["due_date"] == "2027-03-15"
    rid = ret["id"]
    wp = m.get(f"{cbase}/returns/{rid}").json()
    for row in wp["trial_balance"]["rows"]:
        code = MAP.get(row["name"])
        if code:
            rr = m.patch(
                f"{cbase}/returns/{rid}/accounts/{row['account_id']}", {"tax_category_code": code}
            )
            assert rr.status_code == 200, rr.text
    return rid, wp


def test_business_workpaper_ties(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["base"]  # the owning family opens it
    rid, _ = _business(ws)
    r = m.post(
        f"{base}/returns/{rid}/book-tax",
        {
            "description": "Penalties",
            "kind": "permanent",
            "m1_line": "3",
            "m3_line": "III-9",
            "amount": "500",
            "authority": "Sec. 162(f)",
        },
    )
    assert r.status_code == 201, r.text
    bad = m.post(
        f"{base}/returns/{rid}/book-tax",
        {"description": "x", "kind": "permanent", "m1_line": "99", "amount": "1", "authority": "x"},
    )
    assert bad.status_code == 422

    wp = m.get(f"{base}/returns/{rid}").json()
    tb = wp["trial_balance"]
    assert tb["loaded"] and tb["out_of_balance"] == "0.00"
    assert tb["book_income"] == "227666.67"
    assert tb["unmapped"] == []
    assert tb["balance_sheet"]["difference"] == "0.00"
    company_view = m.get(f"{ws['cbase']}/returns/{rid}").json()
    assert any("No owners are visible" in f for f in company_view["flags"])

    a = wp["assets"]
    row = a["rows"][0]
    assert row["tax_current"] == "7142.86"  # 7-year 200DB half-year by formula
    assert row["book_current"] == "8333.33"  # 50,000 x 10/60
    assert a["totals"]["tb_variance"] == "0.00"

    m1 = wp["m1"]
    lines = {ln["line"]: Decimal(ln["amount"]) for ln in m1["lines"]}
    assert lines["3b"] == Decimal("2000.00")  # 50% of meals
    assert lines["3a"] == Decimal("1190.47")  # book over tax depreciation
    assert lines["3"] == Decimal("500.00")
    assert m1["income_per_return"] == "231357.14"
    assert m1["expected"] == "231357.14" and m1["difference"] == "0.00"
    assert wp["preview"]["ordinary_business_income"] == "231357.14"

    m3 = {x["line"]: x for x in wp["m3"]["rows"]}
    assert not wp["m3"]["required"]
    assert m3["III-8"]["permanent"] == "2000.00"
    assert m3["III-24"]["temporary"] == "1190.47"
    assert m3["III-9"]["permanent"] == "500.00"
    temps = {t["key"]: t for t in wp["temporary"]}
    assert temps["depreciation"]["ending"] == "1190.47"

    # Apportionment: MD single sales, VA double-weighted sales.
    r = m.patch(
        f"{base}/returns/{rid}",
        {
            "apportionment": {
                "everywhere": {"sales": "500000", "payroll": "200000", "property_end": "50000"},
                "states": [
                    {
                        "state": "md",
                        "sales": "300000",
                        "payroll": "150000",
                        "property_end": "50000",
                    },
                    {"state": "VA", "sales": "100000", "payroll": "50000"},
                    {"state": "NV"},
                ],
            },
            "owners": {ws["taxpayer"]["id"]: {"beginning_basis": "10000"}},
        },
    )
    assert r.status_code == 200, r.text
    wp = m.get(f"{base}/returns/{rid}").json()
    st = {s["state"]: s for s in wp["apportionment"]["states"]}
    assert st["MD"]["result"]["pct"] == "0.600000"
    assert st["VA"]["result"]["pct"] == "0.162500"
    assert st["NV"]["result"] is None and st["NV"]["flags"]
    assert wp["apportionment"]["suggestions"]["sales"] == "500000.00"

    b = wp["basis"]["owners"][0]
    assert b["distributions_source"].startswith("books")
    # 10,000 + 231,357.14 income - 40,000 distributions - 2,000 meals - 500 penalties
    assert b["result"]["ending_stock"] == "198857.14"
    assert wp["m2"]["ending"] == "188857.14"  # AAA starts at zero
    assert wp["m2"]["title"].startswith("Schedule M-2: accumulated")

    # Adjusting entry flows through the adjusted TB and book income.
    rows = {x["name"]: x for x in wp["trial_balance"]["rows"]}
    r = m.post(
        f"{base}/returns/{rid}/ajes",
        {
            "description": "Accrue year-end rent",
            "lines": [
                {"account_id": rows["Rent"]["account_id"], "amount": "1000"},
                {"account_id": rows["Term Loan"]["account_id"], "amount": "-1000"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    unbalanced = m.post(
        f"{base}/returns/{rid}/ajes",
        {
            "description": "x",
            "lines": [
                {"account_id": rows["Rent"]["account_id"], "amount": "1"},
                {"account_id": rows["Sales"]["account_id"], "amount": "2"},
            ],
        },
    )
    assert unbalanced.status_code == 422
    wp = m.get(f"{base}/returns/{rid}").json()
    assert wp["trial_balance"]["book_income"] == "226666.67"
    assert wp["m1"]["income_per_return"] == "230357.14"

    x = m.get(f"{base}/returns/{rid}/export")
    assert x.status_code == 200
    assert "Sample Ops Inc 2026 Tax Workpapers.xlsx" in x.headers["content-disposition"]
    from openpyxl import load_workbook

    names = load_workbook(io.BytesIO(x.content)).sheetnames
    assert "Schedule M-1" in names and "Fixed Assets" in names


def test_signoff_and_status(ws: dict[str, Any], make_user: Any) -> None:
    m, base = ws["m"], ws["cbase"]
    rid, _ = _business(ws)
    r = m.post(f"{base}/returns/{rid}/signoff", {"section": "tb", "action": "review"})
    assert r.status_code == 409  # prepare first
    assert (
        m.post(f"{base}/returns/{rid}/signoff", {"section": "tb", "action": "prepare"}).status_code
        == 200
    )
    r = m.post(f"{base}/returns/{rid}/signoff", {"section": "tb", "action": "review"})
    assert r.status_code == 409 and "someone other" in r.text
    assert m.patch(f"{base}/returns/{rid}", {"status": "ready"}).status_code == 409


def test_duplicate_and_wrong_subject(ws: dict[str, Any]) -> None:
    m, base = ws["m"], ws["cbase"]
    body = {"subject_kind": "entity", "subject_id": ws["entity"]["id"], "tax_year": 2026}
    assert m.post(f"{base}/returns", body).status_code == 201
    assert m.post(f"{base}/returns", body).status_code == 409
    other = m.post("/tenants", {"name": "Other Group"}).json()
    r = m.post(f"/t/{other['id']}/returns", body)
    assert r.status_code == 404


def test_individual_documents_precalc_and_binder(
    ws: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    m, base, tp = ws["m"], ws["base"], ws["taxpayer"]
    _business(ws)
    r = m.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026}
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    wp = m.get(f"{base}/returns/{rid}").json()
    items = {i["item_key"]: i for i in wp["items"]}
    assert "w2" in items and "k1" in items
    assert items["k1"]["payer"] == "Sample Ops Inc"
    # K-1 comes from the Gameplan business return.
    k1 = wp["k1s"][0]
    assert k1["source"] == "Gameplan business return"
    assert k1["ordinary_income"] == "230857.14"  # no penalty row here

    w2 = items["w2"]
    r = m.patch(
        f"{base}/returns/{rid}/items/{w2['id']}",
        {"data": {"w2_wages": "150,000", "federal_withholding": "30000"}},
    )
    assert r.status_code == 200, r.text
    bad = m.patch(f"{base}/returns/{rid}/items/{w2['id']}", {"data": {"nope": "1"}})
    assert bad.status_code == 422
    up = m.client.post(
        f"{base}/returns/{rid}/documents",
        params={"name": "W-2 Sample Employer.pdf", "item_id": w2["id"]},
        content=_blank_pdf(2),
        headers=m.h(),
    )
    assert up.status_code == 201, up.text
    exe = m.client.post(
        f"{base}/returns/{rid}/documents",
        params={"name": "run.exe"},
        content=b"MZ\x90\x00binary",
        headers=m.h(),
    )
    assert exe.status_code == 415

    wp = m.get(f"{base}/returns/{rid}").json()
    w2 = next(i for i in wp["items"] if i["item_key"] == "w2")
    assert w2["status"] == "received" and len(w2["documents"]) == 1
    assert wp["inputs"]["w2_wages"] == "150000.00"
    pre = wp["precalc"]["lines"]
    assert pre["wages"] == "150000.00"
    assert Decimal(pre["k1_income"]) > 0
    assert pre["federal_withholding"] == "30000.00"

    dl = m.get(f"{base}/returns/{rid}/documents/{w2['documents'][0]['id']}")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF-")

    from app import pdf

    monkeypatch.setattr(pdf, "html_to_pdf", lambda html: _blank_pdf(3))
    r = m.post(f"{base}/returns/{rid}/binders")
    assert r.status_code == 202, r.text
    binders = m.get(f"{base}/returns/{rid}/binders").json()
    assert binders[0]["status"] == "ready", binders
    assert binders[0]["pages"] == 5  # 3 front pages + 2-page W-2
    f = m.get(f"{base}/returns/{rid}/binders/{binders[0]['id']}/pdf")
    assert (
        f.status_code == 200
        and "Owner Sample 2026 Prep Binder.pdf" in f.headers["content-disposition"]
    )

    x = m.get(f"{base}/returns/{rid}/export")
    assert x.status_code == 200
    assert "Pre-Calculation and Input Listing" in x.headers["content-disposition"]

    # Roll forward to next year carries the item list.
    r = m.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2027}
    )
    assert r.status_code == 201
    assert any("carried" in n for n in r.json()["notes"])


def test_foreign_tenant_gets_404(ws: dict[str, Any], make_user: Any) -> None:
    m, base, cbase = ws["m"], ws["base"], ws["cbase"]
    rid, wp = _business(ws)
    acct = wp["trial_balance"]["rows"][0]["account_id"]
    bt = m.post(
        f"{cbase}/returns/{rid}/book-tax",
        {"description": "x", "kind": "permanent", "m1_line": "3", "amount": "1", "authority": "x"},
    ).json()["id"]
    ind = m.post(
        f"{base}/returns",
        {"subject_kind": "taxpayer", "subject_id": ws["taxpayer"]["id"], "tax_year": 2026},
    ).json()["id"]
    item = m.get(f"{base}/returns/{ind}").json()["items"][0]["id"]
    doc = m.client.post(
        f"{base}/returns/{ind}/documents",
        params={"name": "a.pdf", "item_id": item},
        content=_blank_pdf(),
        headers=m.h(),
    ).json()["id"]
    aje = "00000000-0000-0000-0000-000000000001"
    outsider = make_user("Manager")  # not a member, not firm-wide
    calls = [
        ("get", f"{base}/returns", None),
        (
            "post",
            f"{base}/returns",
            {"subject_kind": "entity", "subject_id": ws["entity"]["id"], "tax_year": 2030},
        ),
        ("get", f"{cbase}/returns/{rid}", None),
        ("patch", f"{cbase}/returns/{rid}", {"preparer": "x"}),
        ("delete", f"{cbase}/returns/{rid}", None),
        ("post", f"{cbase}/returns/{rid}/signoff", {"section": "tb", "action": "prepare"}),
        ("patch", f"{cbase}/returns/{rid}/accounts/{acct}", {"tax_category_code": None}),
        (
            "post",
            f"{cbase}/returns/{rid}/ajes",
            {
                "description": "x",
                "lines": [
                    {"account_id": acct, "amount": "1"},
                    {"account_id": acct, "amount": "-1"},
                ],
            },
        ),
        ("delete", f"{cbase}/returns/{rid}/ajes/{aje}", None),
        (
            "post",
            f"{cbase}/returns/{rid}/book-tax",
            {
                "description": "x",
                "kind": "permanent",
                "m1_line": "3",
                "amount": "1",
                "authority": "x",
            },
        ),
        ("patch", f"{cbase}/returns/{rid}/book-tax/{bt}", {"amount": "2"}),
        ("delete", f"{cbase}/returns/{rid}/book-tax/{bt}", None),
        ("post", f"{base}/returns/{ind}/items", {"name": "x"}),
        ("patch", f"{base}/returns/{ind}/items/{item}", {"status": "na"}),
        ("delete", f"{base}/returns/{ind}/items/{item}", None),
        ("get", f"{base}/returns/{ind}/documents/{doc}", None),
        ("patch", f"{base}/returns/{ind}/documents/{doc}", {"item_id": None}),
        ("delete", f"{base}/returns/{ind}/documents/{doc}", None),
        ("get", f"{base}/returns/{ind}/binders", None),
        ("post", f"{base}/returns/{ind}/binders", None),
        ("get", f"{base}/returns/{ind}/binders/{aje}/pdf", None),
        ("get", f"{cbase}/returns/{rid}/export", None),
    ]
    for method, url, body in calls:
        kw = {"json": body} if body is not None else {}
        r = getattr(outsider, method)(url, **kw)
        assert r.status_code == 404, (method, url, r.status_code)
        assert "Sample" not in r.text
    up = outsider.client.post(
        f"{base}/returns/{ind}/documents",
        params={"name": "a.pdf"},
        content=_blank_pdf(),
        headers=outsider.h(),
    )
    assert up.status_code == 404
    # Nothing changed for the member.
    assert m.get(f"{cbase}/returns/{rid}").status_code == 200
    assert m.get(f"{base}/returns/{ind}/documents/{doc}").status_code == 200
