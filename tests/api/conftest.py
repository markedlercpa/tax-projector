"""API test harness: a real Postgres database owned by a non-superuser role (so RLS applies),
migrations and seed applied, a fake Entra issuer, inline jobs and a mocked Intuit."""

import os
import secrets
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "api"
sys.path.insert(0, str(API))

ADMIN_URL = os.environ.get(
    "TEST_PG_ADMIN_URL", "postgresql://postgres@/postgres?host=/tmp&port=5433"
)
DB_NAME = "taxplan_test"
APP_ROLE = "taxplan_test_app"
APP_PW = "test-only-password"


def _app_url() -> str:
    base = psycopg.conninfo.conninfo_to_dict(ADMIN_URL)
    host, port = base.get("host", "localhost"), base.get("port", "5432")
    return f"postgresql://{APP_ROLE}:{APP_PW}@/{DB_NAME}?host={host}&port={port}"


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[str]:
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
        c.execute(f"DROP ROLE IF EXISTS {APP_ROLE}")
        c.execute(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PW}' NOSUPERUSER NOBYPASSRLS")
        c.execute(f"CREATE DATABASE {DB_NAME} OWNER {APP_ROLE}")
    url = _app_url()
    os.environ.update(
        {
            "DATABASE_URL": url,
            "TOKEN_ENC_KEY": secrets.token_urlsafe(48),
            "STATE_SIGNING_KEY": secrets.token_urlsafe(48),
            "JOB_MODE": "inline",
            "INTUIT_CLIENT_ID": "test-client",
            "INTUIT_CLIENT_SECRET": "test-secret",
            "INTUIT_ENV": "sandbox",
            "INTUIT_REDIRECT_URI": "https://web.example.test/api/qbo/callback",
            "ENTRA_TENANT_ID": "test-tenant",
            "ENTRA_API_AUDIENCE": "api://test-api",
        }
    )
    if Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome").exists():
        os.environ.setdefault(
            "PDF_CHROMIUM_PATH", "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"
        )
    from alembic import command
    from alembic.config import Config

    from app import config, db, seed

    config.set_settings(config.Settings())
    db.reset_engine()
    cfg = Config(str(API / "alembic.ini"))
    cfg.set_main_option("script_location", str(API / "migrations"))
    command.upgrade(cfg, "head")
    seed.main()
    yield url
    db.reset_engine()


@pytest.fixture(scope="session")
def issuer() -> Any:
    from tests.api.fake_issuer import FakeIssuer

    return FakeIssuer()


@pytest.fixture(scope="session")
def client(database: str, issuer: Any) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    app.state.token_verifier = issuer.verifier()
    with TestClient(app) as c:
        yield c


class User:
    def __init__(self, client: Any, issuer: Any, roles: list[str], email: str | None = None):
        import uuid

        self.oid = str(uuid.uuid4())
        self.email = email or f"{self.oid[:8]}@edlerzain.test"
        self.client = client
        self.token = issuer.token(roles, oid=self.oid, email=self.email)

    def h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def get(self, url: str, **kw: Any) -> Any:
        return self.client.get(url, headers=self.h(), **kw)

    def post(self, url: str, json: Any = None, **kw: Any) -> Any:
        return self.client.post(url, headers=self.h(), json=json, **kw)

    def put(self, url: str, json: Any = None, **kw: Any) -> Any:
        return self.client.put(url, headers=self.h(), json=json, **kw)

    def patch(self, url: str, json: Any = None, **kw: Any) -> Any:
        return self.client.patch(url, headers=self.h(), json=json, **kw)

    def delete(self, url: str, **kw: Any) -> Any:
        return self.client.delete(url, headers=self.h(), **kw)


@pytest.fixture
def make_user(client: Any, issuer: Any) -> Any:
    def _make(*roles: str, email: str | None = None) -> User:
        return User(client, issuer, list(roles), email)

    return _make


@pytest.fixture
def partner(make_user: Any) -> User:
    return make_user("Partner", "Admin")


@pytest.fixture
def workspace(partner: User) -> dict[str, Any]:
    """A fresh tenant with one entity, one MFJ taxpayer at 100% and a 2026 plan."""
    t = partner.post("/tenants", {"name": f"Test Group {secrets.token_hex(3)}"}).json()
    base = f"/t/{t['id']}"
    e = partner.post(f"{base}/entities", {"legal_name": "Test Op Co", "fye_month": 12}).json()
    tp = partner.post(f"{base}/taxpayers", {"display_name": "Test Couple"}).json()
    partner.post(
        f"{base}/ownership",
        {"owner_taxpayer_id": tp["id"], "owned_entity_id": e["id"], "profit_pct": "100"},
    )
    p = partner.post(f"{base}/plans", {"tax_year": 2026, "ytd_period_end": "2026-11-30"}).json()
    return {"tenant": t, "entity": e, "taxpayer": tp, "plan": p, "base": base}


@pytest.fixture
def intuit() -> Iterator[Any]:
    from app.qbo import client as qbo_client
    from tests.api.qbo_mock import Intuit

    mock = Intuit()
    qbo_client.set_http_factory(mock.factory)
    yield mock
    qbo_client.set_http_factory(lambda: __import__("httpx").Client(timeout=30.0))


def connect_qbo(user: User, ws: dict[str, Any], realm: str | None = None) -> Any:
    """Run the OAuth flow end to end against the mock. Returns the callback response."""
    from urllib.parse import parse_qs, urlparse

    realm = realm or str(9130000000000 + secrets.randbelow(10**9))
    r = user.post(f"{ws['base']}/entities/{ws['entity']['id']}/qbo/connect")
    assert r.status_code == 200, r.text
    state = parse_qs(urlparse(r.json()["authorize_url"]).query)["state"][0]
    return user.client.get(
        "/qbo/callback",
        params={"state": state, "code": "auth-code", "realmId": realm},
        follow_redirects=False,
    )
