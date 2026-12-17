"""Projection grid, overrides, calculation with trace, Draft PDF, and role enforcement."""

from decimal import Decimal
from typing import Any

import pytest


@pytest.fixture
def sample(partner: Any) -> dict[str, Any]:
    t = next(x for x in partner.get("/tenants").json() if x["name"] == "Sample Holdings Group")
    base = f"/t/{t['id']}"
    plan = partner.get(f"{base}/plans").json()[0]
    ent = partner.get(f"{base}/entities").json()[0]
    tp = partner.get(f"{base}/taxpayers").json()[0]
    return {
        "base": base,
        "plan": plan["id"],
        "entity": ent["id"],
        "taxpayer": tp["id"],
        "grid": f"{base}/plans/{plan['id']}/entities/{ent['id']}/projections",
    }


def _rows(grid: dict[str, Any]) -> dict[str, Any]:
    return {r["tax_category_code"]: r for r in grid["rows"]}


def test_grid_from_seed(partner: Any, sample: dict[str, Any]) -> None:
    g = partner.get(sample["grid"]).json()
    r = _rows(g)
    assert g["months_covered"] == 11 and g["rates_verified"] is False
    sales = r["INC_GROSS_RECEIPTS"]
    assert (sales["py_actual"], sales["py_ytd"], sales["cy_ytd"]) == (
        "1200000.00",
        "1080000.00",
        "1155000.00",
    )
    assert sales["method"] == "annualize" and sales["remaining"] == "105000.00"
    assert sales["fy_projection"] == "1260000.00"
    assert sales["trace"][0]["rule"]


def test_method_change_recalculates(partner: Any, sample: dict[str, Any]) -> None:
    url = f"{sample['grid']}/EXP_RENT"
    g = partner.put(url, {"method": "py_seasonality"}).json()
    rent = _rows(g)["EXP_RENT"]
    # 57750 x (60000 / 55000) - 57750 = 5250
    assert rent["remaining"] == "5250.00" and rent["fy_projection"] == "63000.00"
    g = partner.put(url, {"method": "fixed", "fixed_monthly": "6000.00"}).json()
    assert _rows(g)["EXP_RENT"]["fy_projection"] == "63750.00"
    g = partner.put(url, {"method": "hold_at_py"}).json()
    assert _rows(g)["EXP_RENT"]["fy_projection"] == "60000.00"
    assert partner.put(url, {"method": "fixed"}).status_code == 422
    assert partner.put(url, {"method": "fixed", "fixed_monthly": 6000.5}).status_code == 422
    partner.put(url, {"method": "annualize"})


def test_override_requires_reason_and_marks_cell(partner: Any, sample: dict[str, Any]) -> None:
    url = f"{sample['base']}/plans/{sample['plan']}/adjustments"
    body = {
        "target_kind": "projection",
        "entity_id": sample["entity"],
        "tax_category_code": "EXP_OTHER",
        "amount": "2500.00",
    }
    assert partner.post(url, body | {"reason": "   "}).status_code == 422
    assert partner.post(url, body).status_code == 422
    adj = partner.post(
        url, body | {"reason": "Known Q4 software renewal", "category": "Known event"}
    )
    assert adj.status_code == 201
    other = _rows(partner.get(sample["grid"]).json())["EXP_OTHER"]
    assert other["overridden"] and other["override"] == "2500.00"
    # 38500 / 11 x 1 = 3500; + 2500 override
    assert other["fy_projection"] == "44500.00"
    assert partner.delete(f"{url}/{adj.json()['id']}").status_code == 204
    assert not _rows(partner.get(sample["grid"]).json())["EXP_OTHER"]["overridden"]


def test_calculation_with_trace(partner: Any, sample: dict[str, Any]) -> None:
    r = partner.post(f"{sample['base']}/plans/{sample['plan']}/calculate")
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    ent = res["entities"][0]
    # Annualized: sales 1,260,000; cogs 504,000; officer 150,000; salaries 234,000; rent 63,000;
    # meals 12,600; ent 3,000; other 42,000. Book income 251,400. M-1: meals 6,300, ent 3,000.
    assert ent["book_income"] == "251400.00"
    assert ent["meals_nondeductible"] == "6300.00"
    assert ent["entertainment_nondeductible"] == "3000.00"
    assert ent["ordinary_business_income"] == "260700.00"
    assert ent["k1s"][0]["profit_pct"] == "100.0000"
    tp = res["taxpayers"][0]
    assert tp["agi"] == "410700.00"
    keys = [t["key"] for t in tp["trace"]]
    assert keys[-1] == "1040.total_federal_tax"
    assert all(t["authority"] for t in tp["trace"])
    assert Decimal(res["projected_federal_tax"]) == Decimal(tp["total_federal_tax"]) > 0
    assert res["rates_verified"] is False
    latest = partner.get(f"{sample['base']}/plans/{sample['plan']}/calculation").json()
    assert latest["id"] == r.json()["id"]


def test_draft_pdf(partner: Any, sample: dict[str, Any], monkeypatch: Any) -> None:
    import os

    import app.pdf as pdf

    if not os.environ.get("PDF_CHROMIUM_PATH"):
        monkeypatch.setattr(pdf, "html_to_pdf", lambda html: b"%PDF-1.4 stub " + html.encode())
    base = f"{sample['base']}/plans/{sample['plan']}"
    partner.post(f"{base}/calculate")
    d = partner.post(f"{base}/pdf")
    assert d.status_code == 202
    info = partner.get(f"{base}/deliverables").json()[0]
    assert info["status"] == "ready", info
    dl = partner.get(f"{sample['base']}/deliverables/{info['id']}/download")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF")
    disp = dl.headers["content-disposition"]
    assert "Sample Holdings Group 2026 Tax Plan" in disp and "draft" not in disp.lower()


def test_pdf_html_has_watermark_and_no_em_dash(partner: Any, sample: dict[str, Any]) -> None:
    from app.db import DbScope, scoped_session
    from app.models import CalcRun
    from app.pdf import render_plan_html

    partner.post(f"{sample['base']}/plans/{sample['plan']}/calculate")
    tid = sample["base"].split("/")[2]
    with scoped_session(DbScope(tenant_id=tid)) as db:
        run = db.query(CalcRun).order_by(CalcRun.created_at.desc()).first()
        html = render_plan_html("Sample Holdings Group", 2026, run)
    assert html.count('class="page') == 4
    assert 'class="watermark">DRAFT' in html
    assert "Rates unverified" in html
    assert "11200 Rockville Pike, Suite 250, North Bethesda, MD 20852" in html
    assert "\u2014" not in html


def test_role_enforcement(make_user: Any, partner: Any, sample: dict[str, Any]) -> None:
    viewer = make_user("Viewer")
    preparer = make_user("Preparer")
    tid = sample["base"].split("/")[2]
    for u, role in ((viewer, "viewer"), (preparer, "viewer")):
        partner.post(f"{sample['base']}/members", {"email": u.email, "plan_role": role})
    calc_url = f"{sample['base']}/plans/{sample['plan']}/calculate"
    assert viewer.get(sample["grid"]).status_code == 200
    assert viewer.post(calc_url).status_code == 403
    assert viewer.post("/tenants", {"name": "x"}).status_code == 403
    # Preparer with only a viewer assignment cannot edit; with a preparer assignment can.
    assert preparer.post(calc_url).status_code == 403
    prep2 = make_user("Preparer")
    partner.post(f"{sample['base']}/members", {"email": prep2.email, "plan_role": "preparer"})
    assert prep2.post(calc_url).status_code == 200
    assert (
        prep2.post(
            f"{sample['base']}/members", {"email": "a@b.test", "plan_role": "viewer"}
        ).status_code
        == 403
    )
    admin = make_user("Admin")
    assert admin.get(f"/t/{tid}").status_code == 200
    assert admin.post(calc_url).status_code == 403  # Admin cannot edit projections
    assert admin.post("/rates/2026/verify").status_code == 403  # Partner only


def test_partner_verifies_rates(make_user: Any, sample: dict[str, Any]) -> None:
    p = make_user("Partner")
    assert p.get("/rates/2026").json()["verified"] is False
    assert p.post("/rates/2026/verify").status_code == 200
    assert p.get("/rates/2026").json()["verified"] is True
    from sqlalchemy import text

    from app.db import DbScope, scoped_session

    with scoped_session(DbScope()) as db:  # reset for other tests
        db.execute(
            text(
                "update tax_rate_table set verified = false, verified_by = null, verified_at = null"
            )
        )


def test_every_write_is_audited(partner: Any, sample: dict[str, Any]) -> None:
    actions = {a["action"] for a in partner.get(f"{sample['base']}/activity").json()}
    assert {
        "projection.method",
        "adjustment.create",
        "adjustment.delete",
        "calc.run",
        "member.add",
        "tenant.seed",
    } <= actions
