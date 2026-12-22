"""Intuit OAuth 2.0 and QuickBooks Online read-only API calls.

Read only: this module calls no QBO write endpoint. Access tokens live in memory only.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
REVOKE_URL = "https://developer.api.intuit.com/v2/oauth2/tokens/revoke"
SCOPE = "com.intuit.quickbooks.accounting"
MINOR_VERSION = "75"


class QboError(RuntimeError):
    def __init__(self, message: str, intuit_tid: str | None = None):
        super().__init__(f"{message} (intuit_tid {intuit_tid})" if intuit_tid else message)
        self.intuit_tid = intuit_tid


class QboAuthError(QboError):
    """Refresh token rejected: connection needs reauthorization."""


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int


HttpFactory = Callable[[], httpx.Client]
_http_factory: HttpFactory = lambda: httpx.Client(timeout=30.0)  # noqa: E731


def _tid(r: httpx.Response, what: str) -> str | None:
    """Capture Intuit's intuit_tid response header so support can trace the call."""
    tid: str | None = r.headers.get("intuit_tid")
    if tid:
        log.info("intuit call %s status %s intuit_tid %s", what, r.status_code, tid)
    return tid


def set_http_factory(f: HttpFactory) -> None:
    """Swap the HTTP client (tests use httpx.MockTransport)."""
    global _http_factory
    _http_factory = f


def authorize_url(state: str) -> str:
    s = get_settings()
    q = {
        "client_id": s.intuit_client_id,
        "response_type": "code",
        "scope": SCOPE,
        "redirect_uri": s.intuit_redirect_uri,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(q)}"


def _token_request(data: dict[str, str]) -> Tokens:
    s = get_settings()
    with _http_factory() as http:
        r = http.post(
            TOKEN_URL,
            data=data,
            auth=(s.intuit_client_id, s.intuit_client_secret),
            headers={"Accept": "application/json"},
        )
    tid = _tid(r, "token")
    if r.status_code in (400, 401):
        # Intuit's OAuth error code (invalid_client, invalid_grant) holds no secret.
        try:
            code = str(r.json().get("error", ""))[:40]
        except ValueError:
            code = ""
        if not (s.intuit_client_id and s.intuit_client_secret):
            code = "client_id_or_secret_not_set"
        detail = f"{r.status_code} {code}".strip()
        raise QboAuthError(f"token endpoint rejected the request ({detail})", tid)
    if r.status_code != 200:
        raise QboError(f"token endpoint returned {r.status_code}", tid)
    j = r.json()
    return Tokens(
        access_token=j["access_token"],
        refresh_token=j["refresh_token"],
        expires_in=int(j.get("expires_in", 3600)),
        refresh_expires_in=int(j.get("x_refresh_token_expires_in", 0)),
    )


def exchange_code(code: str) -> Tokens:
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": get_settings().intuit_redirect_uri,
        }
    )


def refresh(refresh_token: str) -> Tokens:
    return _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})


def revoke(refresh_token: str) -> None:
    s = get_settings()
    with _http_factory() as http:
        r = http.post(
            REVOKE_URL,
            json={"token": refresh_token},
            auth=(s.intuit_client_id, s.intuit_client_secret),
            headers={"Accept": "application/json"},
        )
    tid = _tid(r, "revoke")
    if r.status_code not in (200, 400):  # 400: already revoked or invalid
        raise QboError(f"revoke returned {r.status_code}", tid)


class QboApi:
    def __init__(self, realm_id: str, access_token: str):
        self.realm_id = realm_id
        self.access_token = access_token
        self.calls: list[str] = []

    def _get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        base = get_settings().qbo_api_base
        url = f"{base}/v3/company/{self.realm_id}/{path}"
        self.calls.append(path)
        with _http_factory() as http:
            r = http.get(
                url,
                params=params | {"minorversion": MINOR_VERSION},
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Accept": "application/json",
                },
            )
        tid = _tid(r, path)
        if r.status_code == 401:
            raise QboAuthError("QBO rejected the access token", tid)
        if r.status_code != 200:
            raise QboError(f"QBO {path} returned {r.status_code}", tid)
        data: dict[str, Any] = r.json()
        return data

    def company_name(self) -> str:
        j = self._get(f"companyinfo/{self.realm_id}", {})
        return str(j.get("CompanyInfo", {}).get("CompanyName", ""))

    def accounts(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        start = 1
        while True:
            q = (
                "SELECT * FROM Account WHERE Active IN (true, false) "
                f"STARTPOSITION {start} MAXRESULTS 1000"
            )
            j = self._get("query", {"query": q})
            rows = j.get("QueryResponse", {}).get("Account", [])
            out.extend(rows)
            if len(rows) < 1000:
                return out
            start += 1000

    def trial_balance(self, start: date, end: date, basis: str) -> dict[str, Any]:
        return self._get(
            "reports/TrialBalance",
            {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "accounting_method": basis,
            },
        )

    def report(self, name: str, params: dict[str, str]) -> dict[str, Any]:
        """Any read-only QBO report (AgedReceivableDetail, AgedPayableDetail, ...)."""
        if not name.isalnum():
            raise ValueError("invalid report name")
        return self._get(f"reports/{name}", params)
