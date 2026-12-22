"""QBO connection, books pull, mapping, commit and disconnect against a mocked Intuit."""

from typing import Any
from urllib.parse import parse_qs, urlparse

from tests.api.conftest import connect_qbo


def _conn(partner: Any, ws: dict[str, Any]) -> dict[str, Any]:
    return partner.get(f"{ws['base']}/qbo/connections").json()[0]


def test_connect_stores_encrypted_token(
    partner: Any, workspace: dict[str, Any], intuit: Any
) -> None:
    r = connect_qbo(partner, workspace, realm="9130000000001")
    assert r.status_code == 303
    assert r.headers["location"].endswith("?qbo=connected")
    c = _conn(partner, workspace)
    assert c["status"] == "connected" and c["company_name"] == "Sandbox Company_US_1"
    assert c["realm_id"] == "9130000000001" and c["connected_by"]
    from sqlalchemy import text

    from app.db import scoped_session
    from app.tenancy import system_scope

    with scoped_session(system_scope(workspace["tenant"]["id"])) as db:
        blob = db.execute(text("select refresh_token_enc from qbo_connection")).scalar()
    assert blob and b"rt-0" not in blob
    assert "refresh" not in str(c).lower() or "last_refresh_at" in str(c)


def test_authorize_url_shape(partner: Any, workspace: dict[str, Any]) -> None:
    r = partner.post(f"{workspace['base']}/entities/{workspace['entity']['id']}/qbo/connect")
    q = parse_qs(urlparse(r.json()["authorize_url"]).query)
    assert q["scope"] == ["com.intuit.quickbooks.accounting"]
    assert q["redirect_uri"] == ["https://web.example.test/api/qbo/callback"]


def test_state_is_single_use_and_signed(
    partner: Any, workspace: dict[str, Any], intuit: Any
) -> None:
    r = partner.post(f"{workspace['base']}/entities/{workspace['entity']['id']}/qbo/connect")
    state = parse_qs(urlparse(r.json()["authorize_url"]).query)["state"][0]
    cb = {"code": "c", "realmId": "9130000000002"}
    first = partner.client.get(
        "/qbo/callback", params={"state": state} | cb, follow_redirects=False
    )
    assert "connected" in first.headers["location"]
    again = partner.client.get(
        "/qbo/callback", params={"state": state} | cb, follow_redirects=False
    )
    assert "invalid_state" in again.headers["location"]
    tampered = state[:-3] + ("aaa" if not state.endswith("aaa") else "bbb")
    bad = partner.client.get(
        "/qbo/callback", params={"state": tampered} | cb, follow_redirects=False
    )
    assert "invalid_state" in bad.headers["location"]


def test_realm_in_other_tenant_blocked(
    partner: Any, workspace: dict[str, Any], make_user: Any, intuit: Any
) -> None:
    assert "connected" in connect_qbo(partner, workspace, realm="9130000000003").headers["location"]
    t2 = partner.post("/tenants", {"name": "Second Group"}).json()
    e2 = partner.post(f"/t/{t2['id']}/entities", {"legal_name": "Other Co", "fye_month": 12}).json()
    ws2 = {"base": f"/t/{t2['id']}", "entity": e2}
    r = connect_qbo(partner, ws2, realm="9130000000003")
    assert "realm_in_use" in r.headers["location"]
    assert partner.get(f"/t/{t2['id']}/qbo/connections").json() == []
    assert intuit.revoked  # the unused token was revoked


def test_only_admin_manages_connections(
    make_user: Any, partner: Any, workspace: dict[str, Any]
) -> None:
    p_only = make_user("Partner")
    url = f"{workspace['base']}/entities/{workspace['entity']['id']}/qbo/connect"
    assert p_only.post(url).status_code == 403
    assert partner.post(url).status_code == 200  # Partner + Admin


def test_pull_map_commit_flow(partner: Any, workspace: dict[str, Any], intuit: Any) -> None:
    connect_qbo(partner, workspace)
    base, plan, ent = workspace["base"], workspace["plan"]["id"], workspace["entity"]["id"]
    b = partner.post(f"{base}/plans/{plan}/entities/{ent}/pull")
    assert b.status_code == 202, b.text
    batch = partner.get(f"{base}/batches/{b.json()['id']}").json()
    assert batch["status"] == "pulled" and batch["row_count"] == 15
    assert all(c["balanced"] for c in batch["checks"])
    assert [c["as_of"] for c in batch["checks"]] == ["2025-12-31", "2025-11-30", "2026-11-30"]
    accts = partner.get(f"{base}/entities/{ent}/accounts").json()
    assert len(accts) == 6 and any(not a["active"] for a in accts)  # inactive accounts pulled
    assert any(a["suggested_category_code"] == "EXP_MEALS" for a in accts)

    # Unmapped accounts block commit.
    r = partner.post(f"{base}/batches/{batch['id']}/commit")
    assert r.status_code == 409 and "not mapped" in r.json()["detail"]
    assert (
        partner.post(
            f"{base}/entities/{ent}/accounts/accept-suggestions", {"accept_suggestions": True}
        ).json()["mapped"]
        == 6
    )
    r = partner.post(f"{base}/batches/{batch['id']}/commit")
    assert r.status_code == 200 and r.json()["status"] == "committed"
    # Committed batches are immutable: no second commit.
    assert partner.post(f"{base}/batches/{batch['id']}/commit").status_code == 409

    grid = partner.get(f"{base}/plans/{plan}/entities/{ent}/projections").json()
    rows = {r["tax_category_code"]: r for r in grid["rows"]}
    assert rows["INC_GROSS_RECEIPTS"]["cy_ytd"] == "110000.00"
    assert rows["INC_GROSS_RECEIPTS"]["py_actual"] == "120000.00"
    assert rows["EXP_MEALS"]["py_ytd"] == "5000.00"
    assert grid["months_covered"] == 11
    assert intuit.requests and all(not x.startswith("POST /v3") for x in intuit.requests)

    log = partner.get(f"{base}/activity").json()
    pull = next(a for a in log if a["action"] == "import.pull")
    assert pull["object_id"] == batch["id"]


def test_unbalanced_tb_blocks_commit(partner: Any, workspace: dict[str, Any], intuit: Any) -> None:
    intuit.balanced = False
    connect_qbo(partner, workspace, realm="9130000000004")
    base, plan, ent = workspace["base"], workspace["plan"]["id"], workspace["entity"]["id"]
    bid = partner.post(f"{base}/plans/{plan}/entities/{ent}/pull").json()["id"]
    batch = partner.get(f"{base}/batches/{bid}").json()
    assert not any(c["balanced"] for c in batch["checks"])
    assert batch["checks"][0]["difference"] == "1.00"
    partner.post(f"{base}/entities/{ent}/accounts/accept-suggestions", {"accept_suggestions": True})
    r = partner.post(f"{base}/batches/{bid}/commit")
    assert r.status_code == 409 and "balance" in r.json()["detail"]


def test_refresh_rotates_token_and_needs_reauth(
    partner: Any, workspace: dict[str, Any], intuit: Any
) -> None:
    from app.jobs.tasks import refresh_all

    connect_qbo(partner, workspace, realm="9130000000005")
    url = f"{workspace['base']}/entities/{workspace['entity']['id']}/qbo/refresh"
    assert partner.post(url).status_code == 202
    assert intuit.refresh_counter == 1
    res = refresh_all()
    assert res["ok"] >= 1
    intuit.reject_refresh = True
    partner.post(url)
    c = _conn(partner, workspace)
    assert c["status"] == "needs_reauth" and c["last_error"]


def test_disconnect_revokes_and_deletes(
    partner: Any, workspace: dict[str, Any], intuit: Any
) -> None:
    connect_qbo(partner, workspace, realm="9130000000006")
    url = f"{workspace['base']}/entities/{workspace['entity']['id']}/qbo/disconnect"
    r = partner.post(url)
    assert r.status_code == 200 and r.json()["status"] == "disconnected"
    assert intuit.revoked == ["rt-0"]
    from sqlalchemy import text

    from app.db import DbScope, scoped_session
    from app.tenancy import system_scope

    with scoped_session(system_scope(workspace["tenant"]["id"])) as db:
        assert db.execute(text("select refresh_token_enc from qbo_connection")).scalar() is None
    with scoped_session(DbScope()) as db:
        assert (
            db.execute(
                text("select count(*) from qbo_realm_registry where realm_id = '9130000000006'")
            ).scalar()
            == 0
        )
    assert partner.post(url).status_code == 404
    actions = [a["action"] for a in partner.get(f"{workspace['base']}/activity").json()]
    assert "qbo.disconnect" in actions and "qbo.connect" in actions
    # The realm can now be connected again.
    assert "connected" in connect_qbo(partner, workspace, realm="9130000000006").headers["location"]


def test_callback_returns_to_web_origin(partner: Any) -> None:
    import dataclasses

    from app import config

    before = config.get_settings()
    config.set_settings(dataclasses.replace(before, web_origin="https://web.example.test"))
    try:
        r = partner.get("/qbo/callback", params={"state": "bad"}, follow_redirects=False)
    finally:
        config.set_settings(before)
    assert r.status_code == 303
    assert r.headers["location"].startswith("https://web.example.test/?qbo=")
