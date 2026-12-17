"""Form 1065 and Form 1120 entities through the API, using the seeded sample books and the
seeded (unverified) 2026 rate table."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.api.test_plan import sample  # noqa: F401  (fixture)


@pytest.fixture
def switch(partner: Any, sample: dict[str, Any]) -> Iterator[Any]:  # noqa: F811
    url = f"{sample['base']}/entities/{sample['entity']}"

    def _to(form: str) -> dict[str, Any]:
        r = partner.patch(url, json={"return_form": form})
        assert r.status_code == 200, r.text
        calc = partner.post(f"{sample['base']}/plans/{sample['plan']}/calculate")
        assert calc.status_code == 200, calc.text
        return dict(calc.json()["results"])

    yield _to
    partner.patch(url, json={"return_form": "1120-S"})


def test_c_corp_tax_adds_to_total(switch: Any) -> None:
    res = switch("1120")
    ent = res["entities"][0]
    assert ent["return_form"] == "1120"
    assert ent["ordinary_business_income"] == "260700.00"
    assert ent["federal_tax"] == "54747.00"  # 260,700 x 21%
    assert ent["k1s"] == []
    tp = res["taxpayers"][0]
    assert tp["agi"] == "150000.00"  # W-2 wages only; nothing flows from a 1120
    assert res["corporate_federal_tax"] == "54747.00"
    assert Decimal(res["projected_federal_tax"]) == Decimal(tp["total_federal_tax"]) + Decimal(
        "54747.00"
    )


def test_partnership_drives_se_tax(switch: Any) -> None:
    res = switch("1065")
    ent = res["entities"][0]
    assert ent["ordinary_business_income"] == "260700.00"
    assert ent["k1s"][0]["se_earnings"] == "260700.00"
    tp = res["taxpayers"][0]
    # net 240,756.45. SS base 184,500 less 150,000 of W-2 wages = 34,500 x 12.4% = 4,278.00
    # (Sec. 1402(b)(1)); Medicare 240,756.45 x 2.9% = 6,981.94; total 11,259.94
    assert tp["se_tax"] == "11259.94"
    assert tp["se_tax_deduction"] == "5629.97"
    assert tp["agi"] == "405070.03"
    keys = [t["key"] for t in tp["trace"]]
    assert "1040.se_tax" in keys
    assert res["corporate_federal_tax"] == "0.00"


def test_viewer_cannot_change_return_form(make_user: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    viewer = make_user("Viewer")
    r = viewer.patch(f"{sample['base']}/entities/{sample['entity']}", json={"return_form": "1065"})
    assert r.status_code in (403, 404)


def test_unknown_return_form_rejected(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    r = partner.patch(f"{sample['base']}/entities/{sample['entity']}", json={"return_form": "1041"})
    assert r.status_code == 422


def _latest_html(sample: dict[str, Any]) -> str:  # noqa: F811
    from app.db import DbScope, scoped_session
    from app.models import CalcRun
    from app.pdf import render_plan_html

    tid = sample["base"].split("/")[2]
    with scoped_session(DbScope(tenant_id=tid)) as db:
        run = db.query(CalcRun).order_by(CalcRun.created_at.desc()).first()
        assert run is not None
        return render_plan_html("Sample Holdings Group", 2026, run)


def test_pdf_shows_partnership_and_corporate_lines(
    switch: Any,
    sample: dict[str, Any],  # noqa: F811
) -> None:
    switch("1065")
    html = _latest_html(sample)
    assert "Self-employment tax, Schedule SE" in html and "Guaranteed payments" in html
    switch("1120")
    html = _latest_html(sample)
    assert "Corporate income tax, Sec. 11(b)" in html and "(Form 1120)" in html
    assert "\u2014" not in html
