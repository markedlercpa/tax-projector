"""Families, companies and deals: access through teams, inheritance and per-record roles."""

from typing import Any


def _add_member(partner: Any, tid: str, email: str, role: str) -> None:
    r = partner.post(f"/t/{tid}/members", {"email": email, "plan_role": role})
    assert r.status_code == 201, r.text


def test_entity_becomes_linked_company(partner: Any, workspace: dict[str, Any]) -> None:
    e = workspace["entity"]
    fam = workspace["tenant"]["id"]
    assert e["company_id"] != fam
    company = partner.get(f"/t/{e['company_id']}").json()
    assert company["kind"] == "company" and company["name"] == "Test Op Co"
    # The family still sees the entity in its chart and plans.
    assert [x["id"] for x in partner.get(f"/t/{fam}/entities").json()] == [e["id"]]
    # The company record sees its own entity and no family people.
    assert [x["id"] for x in partner.get(f"/t/{e['company_id']}/entities").json()] == [e["id"]]
    assert partner.get(f"/t/{e['company_id']}/taxpayers").json() == []


def test_family_team_inherits_companies_only(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    fam = workspace["tenant"]["id"]
    company = workspace["entity"]["company_id"]
    staff = make_user("Manager")
    _add_member(partner, fam, staff.email, "manager")
    assert staff.get(f"/t/{fam}").status_code == 200
    assert staff.get(f"/t/{company}").status_code == 200
    # A company-only member sees the company but not the family.
    bookkeeper = make_user("Preparer")
    _add_member(partner, company, bookkeeper.email, "preparer")
    assert bookkeeper.get(f"/t/{company}/entities").status_code == 200
    assert bookkeeper.get(f"/t/{fam}").status_code == 404
    assert bookkeeper.get(f"/t/{fam}/taxpayers").status_code == 404
    listed = {t["id"] for t in staff.get("/tenants").json()}
    assert {fam, company} <= listed
    assert fam not in {t["id"] for t in bookkeeper.get("/tenants").json()}


def test_record_role_caps_firm_role(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    fam = workspace["tenant"]["id"]
    mgr = make_user("Manager")
    _add_member(partner, fam, mgr.email, "viewer")
    assert mgr.get(f"/t/{fam}/taxpayers").status_code == 200
    r = mgr.post(f"/t/{fam}/taxpayers", {"display_name": "Blocked"})
    assert r.status_code == 403


def test_shared_company_unlinks_instead_of_deleting(
    partner: Any, workspace: dict[str, Any]
) -> None:
    fam = workspace["tenant"]["id"]
    e = workspace["entity"]
    other = partner.post("/tenants", {"name": "Second Family"}).json()["id"]
    r = partner.post(f"/t/{other}/companies", {"company_id": e["company_id"]})
    assert r.status_code == 201, r.text
    assert [x["id"] for x in partner.get(f"/t/{other}/entities").json()] == [e["id"]]
    owners = partner.get(f"/t/{e['company_id']}/owners").json()
    assert {o["family_id"] for o in owners} == {fam, other}
    assert partner.delete(f"/t/{other}/entities/{e['id']}").status_code == 204
    assert partner.get(f"/t/{other}/entities").json() == []
    assert partner.get(f"/t/{fam}/entities").json()[0]["id"] == e["id"]
    assert partner.get(f"/t/{e['company_id']}").status_code == 200


def test_cannot_link_company_without_access(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    mgr = make_user("Manager")
    mine = mgr.post("/tenants", {"name": "Manager Family"}).json()["id"]
    r = mgr.post(f"/t/{mine}/companies", {"company_id": workspace["entity"]["company_id"]})
    assert r.status_code == 404
