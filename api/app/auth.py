"""Entra ID access token validation. No bypass exists in this module."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.permissions import ROLES, Action, allowed

KeyResolver = Callable[[str], Any]  # token -> signing key


@dataclass(frozen=True)
class Principal:
    oid: str
    email: str
    name: str
    roles: frozenset[str]

    def can(self, action: Action) -> bool:
        return allowed(self.roles, action)


class TokenVerifier:
    def __init__(self, issuers: list[str], audiences: list[str], key_resolver: KeyResolver):
        self.issuers = issuers
        self.audiences = audiences
        self.key_resolver = key_resolver

    def verify(self, token: str) -> Principal:
        key = self.key_resolver(token)
        claims: dict[str, Any] = jwt.decode(
            token,
            key=key,
            algorithms=["RS256"],
            audience=self.audiences,
            issuer=self.issuers,
            options={"require": ["exp", "iss", "aud", "oid"]},
        )
        roles = frozenset(r for r in claims.get("roles", []) if r in ROLES)
        email = str(
            claims.get("preferred_username") or claims.get("upn") or claims.get("email") or ""
        ).lower()
        return Principal(
            oid=str(claims["oid"]), email=email, name=str(claims.get("name", "")), roles=roles
        )


def entra_verifier() -> TokenVerifier:
    s = get_settings()
    if not s.entra_tenant_id or not s.entra_api_audience:
        raise RuntimeError("ENTRA_TENANT_ID and ENTRA_API_AUDIENCE must be set")
    tid = s.entra_tenant_id
    jwks = jwt.PyJWKClient(
        f"https://login.microsoftonline.com/{tid}/discovery/v2.0/keys", cache_keys=True
    )
    audiences = [s.entra_api_audience]
    if s.entra_api_audience.startswith("api://"):
        audiences.append(s.entra_api_audience.removeprefix("api://"))
    return TokenVerifier(
        issuers=[
            f"https://login.microsoftonline.com/{tid}/v2.0",
            f"https://sts.windows.net/{tid}/",
        ],
        audiences=audiences,
        key_resolver=lambda tok: jwks.get_signing_key_from_jwt(tok).key,
    )


_bearer = HTTPBearer(auto_error=False)


def current_principal(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        return _client_cookie(request)
    verifier: TokenVerifier | None = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        verifier = entra_verifier()
        request.app.state.token_verifier = verifier
    try:
        return verifier.verify(creds.credentials)
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from e


def _client_cookie(request: Request) -> Principal:
    """A client portal session from its cookie. Unsafe methods must also send the
    X-Gameplan-Client header, which a cross-site form cannot set (CSRF)."""
    from app import client_session

    token = request.cookies.get(client_session.COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    if request.method not in ("GET", "HEAD", "OPTIONS") and (
        request.headers.get(client_session.CSRF_HEADER) != "1"
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing client header")
    try:
        return client_session.verify(token)
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again") from e


def require(action: Action) -> Callable[[Principal], Principal]:
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.can(action):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this")
        return p

    return dep
