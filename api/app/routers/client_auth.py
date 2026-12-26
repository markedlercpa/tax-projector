"""Client sign-in for the portal: Google, Microsoft (personal, work or school), an emailed
one-time code, or an emailed magic link. Each ends in a Gameplan session cookie
(app.client_session) that opens the client portal only.

Email sign-in never says whether an address has access: the answer is the same either way, and
mail goes only to addresses with client access on at least one record. Codes and links are
single use, expire in 15 minutes and are stored only as keyed hashes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import Field
from sqlalchemy import func, select

from app import audit, client_session
from app.config import get_settings
from app.crypto import CryptoError, sign_state, verify_state
from app.db import DbScope, scoped_session
from app.models import PortalLogin, TenantMember
from app.permissions import CLIENT_ROLE
from app.schemas import Strict
from app.services import mailer

log = logging.getLogger(__name__)
router = APIRouter(prefix="/portal/auth")

TTL = timedelta(minutes=15)
MAX_PER_HOUR = 5
MAX_ATTEMPTS = 5
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MSA_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"  # personal Microsoft accounts

transport: httpx.BaseTransport | None = None  # tests replace this


@dataclass(frozen=True)
class Provider:
    name: str
    authorize: str
    token: str
    jwks: str

    def client(self) -> tuple[str, str]:
        s = get_settings()
        if self.name == "google":
            return s.google_client_id, s.google_client_secret
        return s.portal_ms_client_id, s.portal_ms_client_secret

    def configured(self) -> bool:
        cid, secret = self.client()
        return bool(cid and secret and get_settings().web_origin)


PROVIDERS = {
    "google": Provider(
        "google",
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "https://www.googleapis.com/oauth2/v3/certs",
    ),
    "microsoft": Provider(
        "microsoft",
        "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "https://login.microsoftonline.com/common/discovery/v2.0/keys",
    ),
}

_jwks: dict[str, jwt.PyJWKClient] = {}


def _default_resolver(provider: str) -> Callable[[str], Any]:
    def resolve(token: str) -> Any:
        url = PROVIDERS[provider].jwks
        client = _jwks.setdefault(url, jwt.PyJWKClient(url, cache_keys=True))
        return client.get_signing_key_from_jwt(token).key

    return resolve


key_resolvers: dict[str, Callable[[str], Any]] = {
    p: _default_resolver(p) for p in PROVIDERS
}  # tests replace these


# Cookies -----------------------------------------------------------------------------------


def _session_response(email: str, name: str, method: str, body: Response) -> Response:
    token = client_session.issue(email, name, method)
    body.set_cookie(
        client_session.COOKIE,
        token,
        max_age=client_session.SESSION_SECONDS,
        httponly=True,
        secure=client_session.secure_cookies(),
        samesite="lax",
        path="/",
    )
    with scoped_session(DbScope()) as db:
        audit.record(
            db,
            tenant_id=None,
            user_oid=client_session.client_oid(email),
            action="portal.sign_in",
            object_type="client_session",
            after={"method": method},
        )
    return body


def _web(path: str) -> str:
    return get_settings().web_origin + path


# Options and session -----------------------------------------------------------------------


@router.get("/options")
def options() -> dict[str, bool]:
    return {
        "google": PROVIDERS["google"].configured(),
        "microsoft": PROVIDERS["microsoft"].configured(),
        "email": mailer.configured(),
    }


@router.get("/session")
def session(request: Request) -> dict[str, str]:
    token = request.cookies.get(client_session.COOKIE)
    if not token:
        raise HTTPException(401, "Sign in required")
    try:
        p = client_session.verify(token)
    except jwt.PyJWTError as e:
        raise HTTPException(401, "Sign in again") from e
    return {"email": p.email, "name": p.name}


@router.post("/logout")
def logout() -> Response:
    r = JSONResponse({"ok": True})
    r.delete_cookie(client_session.COOKIE, path="/")
    return r


# Email: code or magic link -----------------------------------------------------------------


def has_client_access(email: str) -> bool:
    with scoped_session(DbScope(user_email=email)) as db:
        return (
            db.scalars(
                select(TenantMember.id).where(
                    TenantMember.plan_role == CLIENT_ROLE, func.lower(TenantMember.email) == email
                )
            ).first()
            is not None
        )


class EmailIn(Strict):
    email: str = Field(min_length=3, max_length=320)
    kind: str = Field(pattern="^(link|code)$")


@router.post("/email", status_code=202)
def email_sign_in(body: EmailIn, request: Request) -> dict[str, Any]:
    if not mailer.configured():
        raise HTTPException(409, "Email sign-in is not set up")
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address")
    now = datetime.now(UTC)
    ip = request.client.host if request.client else ""
    answer = {"sent": True, "kind": body.kind}  # the same whether or not the email has access
    with scoped_session(DbScope()) as db:
        recent = db.scalar(
            select(func.count(PortalLogin.id)).where(
                PortalLogin.email == email, PortalLogin.created_at > now - timedelta(hours=1)
            )
        )
        if (recent or 0) >= MAX_PER_HOUR:
            return answer
        allowed = has_client_access(email)
        row = PortalLogin(
            email=email,
            kind=body.kind,
            secret_hash="",
            expires_at=now + TTL,
            ip=ip,
            sent=allowed,
        )
        db.add(row)
        db.flush()
        if body.kind == "link":
            secret = secrets.token_urlsafe(32)
            row.secret_hash = client_session.secret_hash(f"link:{secret}")
            message = mailer.link_email(_web(f"/portal/auth/magic#t={secret}"))
        else:
            secret = f"{secrets.randbelow(10**6):06d}"
            row.secret_hash = client_session.secret_hash(f"code:{row.id}:{secret}")
            message = mailer.code_email(secret)
        if not allowed:
            row.used_at = now  # recorded for the rate limit only; nothing is sent
            return answer
    try:
        mailer.send(email, *message)
    except mailer.MailError as e:
        log.warning("portal sign-in email failed: %s", e)
        raise HTTPException(503, "We could not send the email. Try again shortly.") from e
    return answer


class CodeIn(Strict):
    email: str = Field(min_length=3, max_length=320)
    code: str = Field(pattern=r"^\s*\d{6}\s*$")


BAD_CODE = "That code is not right or has expired. Request a new one."


@router.post("/code")
def verify_code(body: CodeIn) -> Response:
    email, code = body.email.strip().lower(), body.code.strip()
    now = datetime.now(UTC)
    with scoped_session(DbScope()) as db:
        rows = db.scalars(
            select(PortalLogin)
            .where(
                PortalLogin.email == email,
                PortalLogin.kind == "code",
                PortalLogin.used_at.is_(None),
                PortalLogin.expires_at > now,
                PortalLogin.attempts < MAX_ATTEMPTS,
            )
            .order_by(PortalLogin.created_at.desc())
            .limit(MAX_PER_HOUR)
        ).all()
        matched = next(
            (
                row
                for row in rows
                if hmac.compare_digest(
                    client_session.secret_hash(f"code:{row.id}:{code}"), row.secret_hash
                )
            ),
            None,
        )
        if matched is None:
            for row in rows:
                row.attempts += 1
            db.commit()
            raise HTTPException(401, BAD_CODE)
        matched.used_at = now
    return _session_response(email, "", "email_code", JSONResponse({"ok": True}))


class MagicIn(Strict):
    token: str = Field(min_length=20, max_length=200)


@router.post("/magic")
def verify_magic(body: MagicIn) -> Response:
    now = datetime.now(UTC)
    with scoped_session(DbScope()) as db:
        row = db.scalars(
            select(PortalLogin).where(
                PortalLogin.secret_hash == client_session.secret_hash(f"link:{body.token}"),
                PortalLogin.kind == "link",
            )
        ).first()
        if row is None or row.used_at is not None or row.expires_at <= now:
            raise HTTPException(401, "This sign-in link has expired or was already used.")
        row.used_at = now
        email = row.email
    return _session_response(email, "", "magic_link", JSONResponse({"ok": True}))


# Google and Microsoft ----------------------------------------------------------------------


def _provider(name: str) -> Provider:
    p = PROVIDERS.get(name)
    if p is None or not p.configured():
        raise HTTPException(404, "Not found")
    return p


def _redirect_uri(name: str) -> str:
    return _web(f"/api/portal/auth/{name}/callback")


@router.get("/{name}/start")
def start(name: str) -> Response:
    p = _provider(name)
    cid, _ = p.client()
    state, nonce, verifier = (secrets.token_urlsafe(24) for _ in range(3))
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = {
        "client_id": cid,
        "response_type": "code",
        "redirect_uri": _redirect_uri(name),
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    r = RedirectResponse(f"{p.authorize}?{urlencode(params)}", status_code=302)
    r.set_cookie(
        client_session.OAUTH_COOKIE,
        sign_state({"p": name, "s": state, "n": nonce, "v": verifier}),
        max_age=600,
        httponly=True,
        secure=client_session.secure_cookies(),
        samesite="lax",
        path="/",
    )
    return r


def _fail(reason: str) -> Response:
    r = RedirectResponse(_web(f"/portal/login?error={reason}"), status_code=302)
    r.delete_cookie(client_session.OAUTH_COOKIE, path="/")
    return r


def _email_from(name: str, claims: dict[str, Any]) -> str:
    """The verified email from an ID token, or "" when the provider does not vouch for it."""
    if name == "google":
        if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
            return ""
        return str(claims.get("email", "")) if claims.get("email_verified") is True else ""
    tid = str(claims.get("tid", ""))
    if claims.get("iss") != f"https://login.microsoftonline.com/{tid}/v2.0":
        return ""
    email = str(claims.get("email", ""))
    if tid == MSA_TENANT:
        return email  # Microsoft verified personal account email
    # Work or school accounts: only when Microsoft says the email domain is verified.
    return email if claims.get("xms_edov") in (True, "1", "true", 1) else ""


@router.get("/{name}/callback")
def callback(name: str, request: Request, code: str = "", state: str = "") -> Response:
    p = _provider(name)
    try:
        saved = verify_state(request.cookies.get(client_session.OAUTH_COOKIE, ""), 600)
    except CryptoError:
        return _fail("expired")
    if saved.get("p") != name or not hmac.compare_digest(str(saved.get("s")), state) or not code:
        return _fail("expired")
    cid, secret = p.client()
    with httpx.Client(timeout=20, transport=transport) as http:
        r = http.post(
            p.token,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": _redirect_uri(name),
                "client_id": cid,
                "client_secret": secret,
                "code_verifier": saved["v"],
            },
        )
    if r.status_code != 200 or "id_token" not in r.json():
        return _fail("provider")
    id_token = r.json()["id_token"]
    try:
        claims: dict[str, Any] = jwt.decode(
            id_token,
            key=key_resolvers[name](id_token),
            algorithms=["RS256"],
            audience=cid,
            options={"require": ["exp", "iss", "aud"], "verify_iss": False},
        )
    except jwt.PyJWTError:
        return _fail("provider")
    if not hmac.compare_digest(str(claims.get("nonce", "")), str(saved["n"])):
        return _fail("provider")
    email = _email_from(name, claims).strip().lower()
    if not EMAIL_RE.match(email):
        return _fail("unverified")
    out = RedirectResponse(_web("/portal"), status_code=302)
    out.delete_cookie(client_session.OAUTH_COOKIE, path="/")
    return _session_response(email, str(claims.get("name", "")), name, out)
