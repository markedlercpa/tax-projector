"""Client portal sessions: a Gameplan-signed token in an HttpOnly cookie.

Clients sign in with Google, Microsoft, an emailed code or a magic link (routers/client_auth).
The session names a verified email and carries no firm role, so it opens the client portal and
nothing else. Staff keep Entra bearer tokens; a bearer token always wins over the cookie.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

import jwt

from app.auth import Principal
from app.config import get_settings

COOKIE = "gp_client"
OAUTH_COOKIE = "gp_oauth"
CSRF_HEADER = "x-gameplan-client"
SESSION_SECONDS = 12 * 3600
ISSUER = "gameplan-portal"


def _key() -> bytes:
    base = get_settings().state_signing_key
    if len(base) < 32:
        raise RuntimeError("STATE_SIGNING_KEY is missing or too short")
    return hmac.new(base.encode(), b"gameplan-client-session-v1", hashlib.sha256).digest()


def client_oid(email: str) -> str:
    return "client:" + hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


def issue(email: str, name: str, method: str) -> str:
    now = int(time.time())
    email = email.strip().lower()
    claims = {
        "iss": ISSUER,
        "sub": client_oid(email),
        "email": email,
        "name": name[:200],
        "amr": method,
        "iat": now,
        "exp": now + SESSION_SECONDS,
    }
    return jwt.encode(claims, _key(), algorithm="HS256")


def verify(token: str) -> Principal:
    claims: dict[str, Any] = jwt.decode(
        token,
        _key(),
        algorithms=["HS256"],
        issuer=ISSUER,
        options={"require": ["exp", "iss", "sub", "email"]},
    )
    return Principal(
        oid=str(claims["sub"]),
        email=str(claims["email"]).lower(),
        name=str(claims.get("name", "")),
        roles=frozenset(),
    )


def secure_cookies() -> bool:
    return get_settings().web_origin.startswith("https://")


def secret_hash(secret: str) -> str:
    return hmac.new(_key(), secret.encode(), hashlib.sha256).hexdigest()
