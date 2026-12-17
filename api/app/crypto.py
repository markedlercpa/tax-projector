"""Field and token encryption (AES-GCM, per-tenant key via HKDF) and signed OAuth state."""

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

VERSION = b"\x01"


class CryptoError(ValueError):
    pass


def _root_key() -> bytes:
    key = get_settings().token_enc_key
    if len(key) < 32:
        raise CryptoError("TOKEN_ENC_KEY is missing or too short")
    return key.encode()


def _derive(tenant_id: str, purpose: str) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"ez-tax-plan/v1",
        info=f"{purpose}:{tenant_id}".encode(),
    ).derive(_root_key())


def encrypt(tenant_id: str, purpose: str, plaintext: str) -> bytes:
    nonce = os.urandom(12)
    aad = f"{purpose}:{tenant_id}".encode()
    return (
        VERSION
        + nonce
        + AESGCM(_derive(tenant_id, purpose)).encrypt(nonce, plaintext.encode(), aad)
    )


def decrypt(tenant_id: str, purpose: str, blob: bytes) -> str:
    if not blob or blob[:1] != VERSION:
        raise CryptoError("unknown ciphertext version")
    nonce, ct = blob[1:13], blob[13:]
    aad = f"{purpose}:{tenant_id}".encode()
    return AESGCM(_derive(tenant_id, purpose)).decrypt(nonce, ct, aad).decode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _state_key() -> bytes:
    key = get_settings().state_signing_key
    if len(key) < 32:
        raise CryptoError("STATE_SIGNING_KEY is missing or too short")
    return key.encode()


def sign_state(payload: dict[str, Any]) -> str:
    body = _b64(json.dumps(payload | {"iat": int(time.time())}, sort_keys=True).encode())
    sig = _b64(hmac.new(_state_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_state(state: str, max_age_seconds: int = 900) -> dict[str, Any]:
    try:
        body, sig = state.split(".", 1)
    except ValueError as e:
        raise CryptoError("malformed state") from e
    expected = _b64(hmac.new(_state_key(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise CryptoError("bad state signature")
    data: dict[str, Any] = json.loads(_unb64(body))
    if int(time.time()) - int(data.get("iat", 0)) > max_age_seconds:
        raise CryptoError("state expired")
    return data
