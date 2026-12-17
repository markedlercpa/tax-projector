"""intuit_tid from Intuit response headers is captured on QBO errors (no database needed)."""

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from app.qbo import client


def _factory(status: int, tid: str | None):  # type: ignore[no-untyped-def]
    headers = {"intuit_tid": tid} if tid else {}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={}, headers=headers)

    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


def test_api_error_carries_intuit_tid() -> None:
    client.set_http_factory(_factory(500, "1-abc-123"))
    with pytest.raises(client.QboError) as e:
        client.QboApi("123", "token").company_name()
    assert e.value.intuit_tid == "1-abc-123"
    assert "1-abc-123" in str(e.value)


def test_auth_error_carries_intuit_tid() -> None:
    client.set_http_factory(_factory(401, "1-def-456"))
    with pytest.raises(client.QboAuthError) as e:
        client.QboApi("123", "token").company_name()
    assert e.value.intuit_tid == "1-def-456"


def test_error_without_tid() -> None:
    client.set_http_factory(_factory(500, None))
    with pytest.raises(client.QboError) as e:
        client.QboApi("123", "token").company_name()
    assert e.value.intuit_tid is None
