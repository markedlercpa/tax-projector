"""Client portal: client members see shared work only, comment by section, never reach staff
routes. Synthetic data only."""

from __future__ import annotations

import os
from typing import Any

import pytest

from tests.api.test_deals import _sell_deal


@pytest.fixture
def stub_pdf(monkeypatch: Any) -> None:
    import app.pdf as pdf

    if not os.environ.get("PDF_CHROMIUM_PATH"):
        monkeypatch.setattr(pdf, "html_to_pdf", lambda html: b"%PDF-1.4 stub " + html.encode())


def _client(make_user: Any, partner: Any, tids: list[str]) -> Any:
    c = make_user()  # no firm roles: a client
    for tid in tids:
        r = partner.post(
            f"/t/{tid}/members",
            {"email": c.email.upper(), "display_name": "Sample Client", "plan_role": "client"},
        )
        assert r.status_code == 201, r.text
    return c


def test_client_sees_shared_work_and_comments(
    partner: Any, make_user: Any, workspace: dict[str, Any], stub_pdf: None
) -> None:
    tid, base = workspace["tenant"]["id"], workspace["base"]
    plan_id = workspace["plan"]["id"]
    company = workspace["entity"]["company_id"]
    deal = _sell_deal(partner, workspace)
    client = _client(make_user, partner, [tid, company, deal["id"]])

    me = client.get("/portal/me").json()
    assert {r["id"] for r in me["records"]} == {tid, company, deal["id"]}
    assert me["is_firm"] is False

    # The tax plan is listed, but no numbers until a reviewer shares the PDF.
    partner.post(f"{base}/plans/{plan_id}/calculate")
    assert partner.post(f"{base}/plans/{plan_id}/pdf").status_code == 202
    d = partner.get(f"{base}/plans/{plan_id}/deliverables").json()[0]
    rec = client.get(f"/portal/r/{tid}").json()
    assert rec["plans"][0]["deliverables"] == []
    assert client.get(f"/portal/r/{tid}/deliverables/{d['id']}/pdf").status_code == 404

    preparer = make_user("Preparer")
    partner.post(f"{base}/members", {"email": preparer.email, "plan_role": "preparer"})
    no = preparer.post(f"{base}/deliverables/{d['id']}/share", {"shared": True})
    assert no.status_code == 403  # a Manager or Partner releases it
    ok = partner.post(f"{base}/deliverables/{d['id']}/share", {"shared": True})
    assert ok.status_code == 200 and ok.json()["shared"] is True

    rec = client.get(f"/portal/r/{tid}").json()
    shared = rec["plans"][0]["deliverables"][0]
    assert shared["id"] == d["id"] and "projected_total_tax" in shared["summary"]
    assert "taxpayers" not in shared["summary"]  # headline numbers only
    pdf = client.get(f"/portal/r/{tid}/deliverables/{d['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # Comments by section, answered by the firm.
    sec = f"plan:{plan_id}"
    c = client.post(f"/portal/r/{tid}/comments", {"section": sec, "body": " Can we discuss Q4? "})
    assert c.status_code == 201, c.text
    assert c.json()["body"] == "Can we discuss Q4?" and c.json()["section_label"] == "2026 tax plan"
    bad = client.post(f"/portal/r/{tid}/comments", {"section": "plan:nope", "body": "x"})
    assert bad.status_code == 422
    firm = partner.get(f"{base}/client-comments").json()
    assert firm["comments"][0]["author_kind"] == "client"
    reply = partner.post(f"{base}/client-comments", {"section": sec, "body": "Yes, call Friday."})
    assert reply.status_code == 201
    res = partner.patch(f"{base}/client-comments/{c.json()['id']}", {"resolved": True})
    assert res.json()["resolved"] is True
    rec = client.get(f"/portal/r/{tid}").json()
    assert [x["author_kind"] for x in rec["comments"]] == ["client", "firm"]

    partner.post(f"/t/{deal['id']}/deal/requests/defaults")
    # The deal shows its stage and request list, not valuations or adjustments.
    dr = client.get(f"/portal/r/{deal['id']}").json()
    assert dr["deal"]["stage"] == "readiness" and dr["deal"]["requests"]
    assert set(dr["deal"]) == {"stage", "status", "description", "dates", "requests"}
    rq = dr["deal"]["requests"][0]["id"]
    assert (
        client.post(
            f"/portal/r/{deal['id']}/comments", {"section": f"request:{rq}", "body": "Uploaded."}
        ).status_code
        == 201
    )

    # Taking it back hides it again.
    partner.post(f"{base}/deliverables/{d['id']}/share", {"shared": False})
    assert client.get(f"/portal/r/{tid}/deliverables/{d['id']}/pdf").status_code == 404


def test_client_never_reaches_staff_routes_or_other_records(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    tid, base = workspace["tenant"]["id"], workspace["base"]
    client = _client(make_user, partner, [tid])
    for url in (
        base,
        f"{base}/entities",
        f"{base}/taxpayers",
        f"{base}/plans",
        f"{base}/returns",
        f"{base}/members",
        f"{base}/client-comments",
        f"{base}/plans/{workspace['plan']['id']}/calculation",
    ):
        assert client.get(url).status_code == 404, url
    assert client.get("/tenants").json() == []
    assert client.get("/home").json()["families"] == []
    assert (
        client.post(f"{base}/client-comments", {"section": "general", "body": "x"}).status_code
        == 404
    )
    # Another record: 404 and no data.
    other = partner.post("/tenants", {"name": "Other Sample Family"}).json()["id"]
    r = client.get(f"/portal/r/{other}")
    assert r.status_code == 404 and "name" not in r.text
    assert (
        client.post(f"/portal/r/{other}/comments", {"section": "general", "body": "x"}).status_code
        == 404
    )
    assert client.get("/portal/r/not-a-uuid").status_code == 404
    # A staff member without client access gets 404 in the portal too.
    staff = make_user("Manager")
    assert staff.get(f"/portal/r/{tid}").status_code == 404
    # A staff Manager given only a client membership still gets no staff access.
    mixed = make_user("Manager")
    partner.post(f"{base}/members", {"email": mixed.email, "plan_role": "client"})
    assert mixed.get(f"{base}/entities").status_code == 404
    assert mixed.get(f"/portal/r/{tid}").status_code == 200


def test_grants_from_configuration(partner: Any, make_user: Any, workspace: dict[str, Any]) -> None:
    from app import client_access

    tid = workspace["tenant"]["id"]
    company = workspace["entity"]["company_id"]
    deal = _sell_deal(partner, workspace)
    name = workspace["tenant"]["name"]
    c = make_user()
    grant = {
        "email": c.email,
        "families": [name[:6] + "*" + name[-3:]],
        "owned_companies": True,
        "deals": ["no such deal"],
        "linked_deals": True,
    }
    first = client_access.apply([grant])
    assert {t.split()[1] for t, *_ in first} >= {tid, company, deal["id"]}
    again = client_access.apply([grant])
    assert sum(a for _, a, _ in again) == 0
    assert {r["id"] for r in c.get("/portal/me").json()["records"]} >= {tid, company, deal["id"]}
    # A staff membership is never turned into client access.
    staff_rows = partner.get(f"/t/{tid}/members").json()
    pe = next(m for m in staff_rows if m["plan_role"] == "partner")["email"]
    client_access.apply([{"email": pe, "families": [name]}])
    roles = {m["email"]: m["plan_role"] for m in partner.get(f"/t/{tid}/members").json()}
    assert roles[pe] == "partner"
