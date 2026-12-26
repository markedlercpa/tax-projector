"""Client sign-in: magic link, emailed code, Google and Microsoft, session cookie limits.
Synthetic data only; no network (mail and providers are mocked)."""

from __future__ import annotations

import dataclasses
import re
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

WEB = "http://web.test"
H = {"X-Gameplan-Client": "1"}


@pytest.fixture
def cfg(client: Any) -> Iterator[None]:
    from app import config

    old = config.get_settings()
    config.set_settings(
        dataclasses.replace(
            old,
            web_origin=WEB,
            graph_client_id="g-id",
            graph_client_secret="g-secret",
            portal_mail_sender="portal@example.test",
            google_client_id="google-id",
            google_client_secret="google-secret",
            portal_ms_client_id="ms-id",
            portal_ms_client_secret="ms-secret",
            state_signing_key=old.state_signing_key or "k" * 40,
        )
    )
    yield
    config.set_settings(old)


@pytest.fixture
def mail(monkeypatch: Any) -> list[tuple[str, str, str]]:
    from app.services import mailer

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, html: sent.append((to, subject, html)))
    return sent


@pytest.fixture
def browser(client: Any, cfg: None) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    with TestClient(client.app) as c:  # its own cookie jar
        yield c


@pytest.fixture
def member(partner: Any, workspace: dict[str, Any]) -> dict[str, Any]:
    email = f"client{int(time.time() * 1000) % 10**8}@example.test"
    tid = workspace["tenant"]["id"]
    r = partner.post(f"/t/{tid}/members", {"email": email, "plan_role": "client"})
    assert r.status_code == 201, r.text
    return {"email": email, "tid": tid, "base": workspace["base"]}


def test_options(browser: Any) -> None:
    assert browser.get("/portal/auth/options").json() == {
        "google": True,
        "microsoft": True,
        "email": True,
    }


def test_magic_link(browser: Any, member: dict[str, Any], mail: list[Any]) -> None:
    r = browser.post("/portal/auth/email", json={"email": member["email"].upper(), "kind": "link"})
    assert r.status_code == 202 and r.json()["sent"] is True
    to, subject, html = mail[-1]
    assert to == member["email"] and subject == "Your Gameplan sign-in link"
    assert "North Bethesda" in html and "\u2014" not in html
    m = re.search(r'href="([^"]+)"', html)
    assert m and m.group(1).startswith(f"{WEB}/portal/auth/magic#t=")
    token = m.group(1).split("#t=")[1]

    assert browser.get("/portal/me").status_code == 401
    ok = browser.post("/portal/auth/magic", json={"token": token})
    assert ok.status_code == 200
    assert "gp_client" in ok.headers["set-cookie"] and "HttpOnly" in ok.headers["set-cookie"]
    me = browser.get("/portal/me").json()
    assert [r["id"] for r in me["records"]] == [member["tid"]] and me["is_firm"] is False
    assert browser.get("/portal/auth/session").json()["email"] == member["email"]

    again = browser.post("/portal/auth/magic", json={"token": token})
    assert again.status_code == 401  # single use

    # Cookie sessions need the client header on writes (CSRF), and open no staff route.
    tid = member["tid"]
    body = {"section": "general", "body": "Hello"}
    assert browser.post(f"/portal/r/{tid}/comments", json=body).status_code == 403
    assert browser.post(f"/portal/r/{tid}/comments", json=body, headers=H).status_code == 201
    for url in (member["base"], f"{member['base']}/entities", f"{member['base']}/plans"):
        assert browser.get(url).status_code == 404, url
    assert browser.get("/tenants").json() == []
    assert (
        browser.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    )

    browser.post("/portal/auth/logout")
    assert browser.get("/portal/me").status_code == 401


def test_unknown_email_gets_same_answer_and_no_mail(browser: Any, mail: list[Any]) -> None:
    r = browser.post("/portal/auth/email", json={"email": "nobody@example.test", "kind": "link"})
    assert r.status_code == 202 and r.json() == {"sent": True, "kind": "link"}
    assert mail == []
    assert (
        browser.post("/portal/auth/email", json={"email": "bad", "kind": "link"}).status_code == 422
    )


def test_code_attempts_and_rate_limit(
    browser: Any, member: dict[str, Any], mail: list[Any]
) -> None:
    e = member["email"]
    assert browser.post("/portal/auth/email", json={"email": e, "kind": "code"}).status_code == 202
    code = re.search(r"\d{6}", mail[-1][1])
    assert code
    wrong = "000000" if code.group(0) != "000000" else "111111"
    assert browser.post("/portal/auth/code", json={"email": e, "code": wrong}).status_code == 401
    ok = browser.post("/portal/auth/code", json={"email": e, "code": f" {code.group(0)} "})
    assert ok.status_code == 200
    assert (
        browser.post("/portal/auth/code", json={"email": e, "code": code.group(0)}).status_code
        == 401
    )

    # Five wrong tries lock a code even before it expires.
    browser.post("/portal/auth/email", json={"email": e, "kind": "code"})
    good = re.search(r"\d{6}", mail[-1][1])
    assert good
    bad = "000000" if good.group(0) != "000000" else "111111"
    for _ in range(5):
        browser.post("/portal/auth/code", json={"email": e, "code": bad})
    assert (
        browser.post("/portal/auth/code", json={"email": e, "code": good.group(0)}).status_code
        == 401
    )

    # At most five requests an hour per address: the sixth sends nothing.
    sent_before = len(mail)
    for _ in range(5):
        browser.post("/portal/auth/email", json={"email": e, "kind": "link"})
    assert len(mail) - sent_before == 3


@pytest.fixture
def idp(monkeypatch: Any) -> dict[str, Any]:
    from app.routers import client_auth

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    state: dict[str, Any] = {"claims": {}}

    def token_endpoint(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id_token": jwt.encode(state["claims"], key, "RS256")})

    monkeypatch.setattr(client_auth, "transport", httpx.MockTransport(token_endpoint))
    for p in ("google", "microsoft"):
        monkeypatch.setitem(client_auth.key_resolvers, p, lambda t: key.public_key())
    return state


def _oauth(browser: Any, idp: dict[str, Any], provider: str, claims: dict[str, Any]) -> Any:
    start = browser.get(f"/portal/auth/{provider}/start", follow_redirects=False)
    assert start.status_code == 302
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert q["redirect_uri"] == [f"{WEB}/api/portal/auth/{provider}/callback"]
    assert q["code_challenge_method"] == ["S256"]
    now = int(time.time())
    idp["claims"] = {"exp": now + 300, "iat": now, "nonce": q["nonce"][0]} | claims
    return browser.get(
        f"/portal/auth/{provider}/callback",
        params={"code": "abc", "state": q["state"][0]},
        follow_redirects=False,
    )


def test_google(browser: Any, member: dict[str, Any], idp: dict[str, Any]) -> None:
    base = {"iss": "https://accounts.google.com", "aud": "google-id", "email": member["email"]}
    r = _oauth(browser, idp, "google", base | {"email_verified": False})
    assert r.headers["location"] == f"{WEB}/portal/login?error=unverified"
    r = _oauth(browser, idp, "google", base | {"email_verified": True, "aud": "someone-else"})
    assert r.headers["location"].endswith("error=provider")
    r = _oauth(browser, idp, "google", base | {"email_verified": True, "name": "Sample Client"})
    assert r.headers["location"] == f"{WEB}/portal"
    me = browser.get("/portal/me").json()
    assert me["records"][0]["id"] == member["tid"] and me["name"] == "Sample Client"
    # A replayed callback with a missing or wrong state fails.
    bad = browser.get(
        "/portal/auth/google/callback",
        params={"code": "x", "state": "nope"},
        follow_redirects=False,
    )
    assert bad.headers["location"].endswith("error=expired")


def test_microsoft_requires_verified_email(
    browser: Any, member: dict[str, Any], idp: dict[str, Any]
) -> None:
    work = "11111111-2222-3333-4444-555555555555"
    base = {
        "aud": "ms-id",
        "tid": work,
        "iss": f"https://login.microsoftonline.com/{work}/v2.0",
        "email": member["email"],
    }
    assert _oauth(browser, idp, "microsoft", base).headers["location"].endswith("error=unverified")
    wrong_iss = base | {"xms_edov": True, "iss": "https://login.microsoftonline.com/other/v2.0"}
    assert _oauth(browser, idp, "microsoft", wrong_iss).headers["location"].endswith("unverified")
    ok = _oauth(browser, idp, "microsoft", base | {"xms_edov": True})
    assert ok.headers["location"] == f"{WEB}/portal"
    msa = "9188040d-6c67-4c5b-b112-36a304b66dad"
    personal = base | {"tid": msa, "iss": f"https://login.microsoftonline.com/{msa}/v2.0"}
    assert _oauth(browser, idp, "microsoft", personal).headers["location"] == f"{WEB}/portal"


def test_staff_bearer_wins_over_client_cookie(
    browser: Any, member: dict[str, Any], partner: Any, mail: list[Any]
) -> None:
    browser.post("/portal/auth/email", json={"email": member["email"], "kind": "link"})
    token = re.search(r"#t=([^\"]+)", mail[-1][2])
    assert token
    browser.post("/portal/auth/magic", json={"token": token.group(1)})
    r = browser.get(f"{member['base']}/entities", headers=partner.h())
    assert r.status_code == 200


def test_not_configured(client: Any) -> None:
    from fastapi.testclient import TestClient

    with TestClient(client.app) as c:
        assert c.get("/portal/auth/options").json() == {
            "google": False,
            "microsoft": False,
            "email": False,
        }
        assert c.get("/portal/auth/google/start").status_code == 404
        assert (
            c.post("/portal/auth/email", json={"email": "a@b.co", "kind": "link"}).status_code
            == 409
        )
