"""Tenant isolation: membership, 404 on every tenant route, and RLS in the database."""

import re
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.main import create_app


@pytest.fixture
def sample(partner: Any) -> dict[str, Any]:
    t = next(x for x in partner.get("/tenants").json() if x["name"] == "Sample Holdings Group")
    base = f"/t/{t['id']}"
    plan = partner.get(f"{base}/plans").json()[0]
    ent = partner.get(f"{base}/entities").json()[0]
    batch = partner.get(f"{base}/plans/{plan['id']}/batches").json()[0]
    acct = partner.get(f"{base}/entities/{ent['id']}/accounts").json()[0]
    adj = partner.get(f"{base}/plans/{plan['id']}/adjustments").json()[0]
    member = partner.post(
        f"{base}/members", {"email": f"{uuid.uuid4().hex[:8]}@x.test", "plan_role": "viewer"}
    ).json()
    calc = partner.post(f"{base}/plans/{plan['id']}/calculate").json()
    owner = partner.get(f"{base}/ownership").json()[0]
    return {
        "tenant_id": t["id"],
        "plan_id": plan["id"],
        "entity_id": ent["id"],
        "batch_id": batch["id"],
        "account_id": acct["id"],
        "adjustment_id": adj["id"],
        "member_id": member["id"],
        "ownership_id": owner["id"],
        "code": "EXP_MEALS",
        "calc": calc,
    }


def test_partner_sees_sample(partner: Any) -> None:
    names = [t["name"] for t in partner.get("/tenants").json()]
    assert "Sample Holdings Group" in names


def test_non_member_cannot_see_sample(make_user: Any, sample: dict[str, Any]) -> None:
    for role in ("Manager", "Preparer", "Viewer"):
        u = make_user(role)
        names = [t["name"] for t in u.get("/tenants").json()]
        assert "Sample Holdings Group" not in names
        assert u.get(f"/t/{sample['tenant_id']}").status_code == 404


def test_member_by_email_sees_workspace(
    partner: Any, make_user: Any, sample: dict[str, Any]
) -> None:
    u = make_user("Viewer")
    partner.post(f"/t/{sample['tenant_id']}/members", {"email": u.email, "plan_role": "viewer"})
    assert "Sample Holdings Group" in [t["name"] for t in u.get("/tenants").json()]
    assert u.get(f"/t/{sample['tenant_id']}").status_code == 200


def test_manager_creates_and_sees_only_own(make_user: Any) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Manager Group"}).json()
    names = [x["name"] for x in m.get("/tenants").json()]
    assert names == ["Manager Group"]
    assert m.get(f"/t/{t['id']}/members").json()[0]["plan_role"] == "manager"


def _tenant_routes() -> list[tuple[str, str]]:
    out = []
    for r in create_app().routes:
        path = getattr(r, "path", "")
        if path.startswith("/t/{tenant_id}"):
            for m in sorted(getattr(r, "methods", set()) - {"HEAD", "OPTIONS"}):
                out.append((m, path))
    return out


def test_route_inventory_is_complete() -> None:
    assert len(_tenant_routes()) >= 30


@pytest.mark.parametrize("method,path", _tenant_routes())
def test_foreign_tenant_404(method: str, path: str, make_user: Any, sample: dict[str, Any]) -> None:
    """Every tenant route, called by a non-member with the foreign tenant's real ids: 404."""
    outsider = make_user("Manager", "Preparer")
    own = outsider.post("/tenants", {"name": "Outsider Group"}).json()
    params = {k: v for k, v in sample.items() if isinstance(v, str)}
    url = re.sub(r"\{(\w+)\}", lambda m: params.get(m.group(1), str(uuid.uuid4())), path)
    r = outsider.client.request(method, url, headers=outsider.h(), json={})
    assert r.status_code == 404, (method, url, r.status_code, r.text)
    assert r.json() == {"detail": "Not found"}
    # Own tenant id with the foreign object ids: also 404 for object routes.
    url_own = url.replace(sample["tenant_id"], own["id"])
    if any(
        k in path
        for k in (
            "{plan_id}",
            "{entity_id}",
            "{batch_id}",
            "{deliverable_id}",
            "{member_id}",
            "{adjustment_id}",
            "{account_id}",
            "{ownership_id}",
        )
    ):
        r2 = outsider.client.request(method, url_own, headers=outsider.h(), json={})
        assert r2.status_code in (403, 404, 422), (method, url_own, r2.status_code, r2.text)
        assert sample["tenant_id"] not in r2.text


def test_random_tenant_404(partner: Any) -> None:
    assert partner.get(f"/t/{uuid.uuid4()}").status_code == 404
    assert partner.get("/t/not-a-uuid").status_code == 404


def test_rls_enforced_in_database(database: str, sample: dict[str, Any]) -> None:
    from app.db import DbScope, scoped_session
    from app.tenancy import system_scope

    other = str(uuid.uuid4())
    with scoped_session(system_scope(sample["tenant_id"])) as db:
        assert db.execute(text("select count(*) from entity")).scalar() == 1
        assert db.execute(text("select count(*) from tb_line")).scalar() > 0
    with scoped_session(DbScope(tenant_id=other)) as db:
        for table in (
            "entity",
            "tb_line",
            "account",
            "plan",
            "manual_adjustment",
            "calc_run",
            "audit_event",
            "qbo_connection",
            "import_batch",
            "tenant",
        ):
            assert db.execute(text(f"select count(*) from {table}")).scalar() == 0, table
    with scoped_session(DbScope()) as db:  # no scope at all
        assert db.execute(text("select count(*) from entity")).scalar() == 0
        assert db.execute(text("select count(*) from tenant")).scalar() == 0


def test_rls_blocks_cross_tenant_write(database: str, sample: dict[str, Any]) -> None:
    from sqlalchemy.exc import ProgrammingError

    from app.db import DbScope, scoped_session

    with pytest.raises(ProgrammingError):
        with scoped_session(DbScope(tenant_id=str(uuid.uuid4()))) as db:
            db.execute(
                text(
                    "insert into taxpayer (tenant_id, display_name, type, filing_status) "
                    "values (:t, 'x', 'couple', 'mfj')"
                ),
                {"t": sample["tenant_id"]},
            )


def test_app_role_cannot_bypass_rls(database: str) -> None:
    from app.db import DbScope, scoped_session

    with scoped_session(DbScope()) as db:
        row = db.execute(
            text("select rolsuper, rolbypassrls from pg_roles where rolname = current_user")
        ).one()
        assert row == (False, False)
        forced = db.execute(
            text(
                "select count(*) from pg_class where relrowsecurity "
                "and relforcerowsecurity and relname = any(:t)"
            ),
            {
                "t": [
                    "tenant",
                    "tenant_member",
                    "entity",
                    "taxpayer",
                    "ownership",
                    "qbo_connection",
                    "plan",
                    "import_batch",
                    "tb_line",
                    "account",
                    "projection_line",
                    "manual_adjustment",
                    "book_tax_item",
                    "calc_run",
                    "deliverable",
                    "audit_event",
                    "fin_balance",
                    "fin_period",
                    "close_period",
                    "close_task",
                    "fin_measurable",
                    "fin_measurable_value",
                    "fin_settings",
                    "qofe_adjustment",
                ]
            },
        ).scalar()
        assert forced == 24


def test_audit_is_append_only(database: str, sample: dict[str, Any]) -> None:
    """No update or delete policy exists, and a trigger refuses changes as a second guard."""
    from app.db import DbScope, scoped_session

    with scoped_session(DbScope(tenant_id=sample["tenant_id"])) as db:
        before = db.execute(text("select count(*) from audit_event")).scalar()
        assert before and before > 0
        db.execute(text("delete from audit_event"))
        db.execute(text("update audit_event set action = 'x'"))
        assert db.execute(text("select count(*) from audit_event")).scalar() == before
        assert db.execute(text("select count(*) from audit_event where action = 'x'")).scalar() == 0
        trg = db.execute(
            text("select count(*) from pg_trigger where tgname = 'audit_event_no_change'")
        )
        assert trg.scalar() == 1
