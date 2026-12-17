"""Test-only token issuer. Lives under /tests; the app never imports it."""

import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import TokenVerifier

ISSUER = "https://login.microsoftonline.com/test-tenant/v2.0"
AUDIENCE = "api://test-api"


class FakeIssuer:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def verifier(self) -> TokenVerifier:
        pub = self.key.public_key()
        return TokenVerifier([ISSUER], [AUDIENCE], key_resolver=lambda _t: pub)

    def token(
        self, roles: list[str], oid: str | None = None, email: str | None = None, **overrides: Any
    ) -> str:
        oid = oid or str(uuid.uuid4())
        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": int(time.time()) + 600,
            "iat": int(time.time()),
            "oid": oid,
            "roles": roles,
            "preferred_username": email or f"{oid[:8]}@example.test",
            "name": f"User {oid[:4]}",
        } | overrides
        return jwt.encode(claims, self.key, algorithm="RS256")
