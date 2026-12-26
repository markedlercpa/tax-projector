"""Sign-in email for the client portal, sent through Microsoft Graph from one firm mailbox.

Only transactional sign-in mail the client asked for goes out here. Client correspondence stays
a draft for its sender to review (firm rule); nothing in Gameplan sends that.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.config import get_settings

transport: httpx.BaseTransport | None = None  # tests replace this
_token: dict[str, Any] = {}


class MailError(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(
        s.graph_client_id and s.graph_client_secret and s.portal_mail_sender and s.web_origin
    )


def _access_token(http: httpx.Client) -> str:
    if _token.get("value") and time.time() < _token.get("expires", 0) - 120:
        return str(_token["value"])
    s = get_settings()
    r = http.post(
        f"https://login.microsoftonline.com/{s.entra_tenant_id}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": s.graph_client_id,
            "client_secret": s.graph_client_secret,
            "scope": "https://graph.microsoft.com/.default",
        },
    )
    if r.status_code != 200:
        raise MailError(f"Microsoft sign-in for mail failed ({r.status_code})")
    body = r.json()
    _token["value"] = body["access_token"]
    _token["expires"] = time.time() + int(body.get("expires_in", 3600))
    return str(_token["value"])


def send(to: str, subject: str, html: str) -> None:
    if not configured():
        raise MailError("Sign-in email is not set up")
    sender = get_settings().portal_mail_sender
    with httpx.Client(timeout=30, transport=transport) as http:
        r = http.post(
            f"https://graph.microsoft.com/v1.0/users/{sender}/sendMail",
            headers={"Authorization": f"Bearer {_access_token(http)}"},
            json={
                "message": {
                    "subject": subject,
                    "body": {"contentType": "HTML", "content": html},
                    "toRecipients": [{"emailAddress": {"address": to}}],
                },
                "saveToSentItems": False,
            },
        )
    if r.status_code not in (200, 202):
        raise MailError(f"Sending sign-in email failed ({r.status_code})")


FOOTER = (
    '<p style="color:#64748b;font-size:9pt">Edler Zain, 11200 Rockville Pike, Suite 250, '
    "North Bethesda, MD 20852. 301-652-8590.<br>If you did not ask to sign in, ignore this "
    "email.</p>"
)
STYLE = "font-family:Aptos,Calibri,Arial,sans-serif;font-size:11pt;color:#0f172a"


def link_email(url: str) -> tuple[str, str]:
    html = (
        f'<div style="{STYLE}"><p>Use this link to sign in to Gameplan, your Edler Zain client '
        f'portal. It works once and expires in 15 minutes.</p><p><a href="{url}" '
        'style="background:#0f766e;color:#fff;padding:10px 18px;border-radius:6px;'
        'text-decoration:none;display:inline-block">Sign in to Gameplan</a></p>'
        f"{FOOTER}</div>"
    )
    return "Your Gameplan sign-in link", html


def code_email(code: str) -> tuple[str, str]:
    html = (
        f'<div style="{STYLE}"><p>Your Gameplan sign-in code is</p>'
        f'<p style="font-size:20pt;font-weight:600;letter-spacing:4px">{code}</p>'
        f"<p>It expires in 15 minutes.</p>{FOOTER}</div>"
    )
    return f"Your Gameplan sign-in code: {code}", html
