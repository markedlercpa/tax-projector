import time
from typing import Any


def test_healthz(client: Any) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_no_token_401(client: Any) -> None:
    assert client.get("/tenants").status_code == 401


def test_bad_tokens_401(client: Any, issuer: Any) -> None:
    from tests.api.fake_issuer import FakeIssuer

    other = FakeIssuer()
    cases = [
        other.token(["Partner"]),  # wrong signing key
        issuer.token(["Partner"], aud="api://someone-else"),
        issuer.token(["Partner"], iss="https://login.microsoftonline.com/other/v2.0"),
        issuer.token(["Partner"], exp=int(time.time()) - 10),
        "not-a-jwt",
    ]
    for tok in cases:
        r = client.get("/tenants", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401, tok


def test_me_reports_roles_and_permissions(make_user: Any) -> None:
    u = make_user("Manager")
    j = u.get("/me").json()
    assert j["roles"] == ["Manager"]
    assert "create_workspace" in j["permissions"]
    assert "manage_connections" not in j["permissions"]


def test_unknown_roles_ignored(make_user: Any) -> None:
    u = make_user("SuperUser")
    assert u.get("/me").json()["roles"] == []
    assert u.get("/tenants").json() == []
