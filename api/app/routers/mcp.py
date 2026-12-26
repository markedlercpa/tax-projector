"""Gameplan MCP connector: Model Context Protocol over streamable HTTP (stateless, JSON replies).

Claude signs in with the same Entra token the web app uses. Every tool calls an Gameplan API route
in process with that token, so roles, row-level security, 404s for non-members and the audit log
apply exactly as they do on screen. The tool list has reads plus a few edits: keying document
amounts, adding documents, book-to-tax rows and building binders. No deletes, sign-offs or
status changes on returns.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.auth import current_principal
from app.config import get_settings

router = APIRouter()

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "gameplan", "title": "Edler Zain Gameplan", "version": "1.0.0"}
INSTRUCTIONS = (
    "Gameplan is Edler Zain's tax planning and compliance workspace. Start with list_clients, then "
    "list_returns for a client, then get_return for the workpaper and pre-calculation. Amounts are "
    "decimal strings. Everything you write is a draft for a qualified team member to review; say "
    "so when you report numbers. Cite the Code section for any tax position."
)

S = {"type": "string"}
ID = {"type": "string", "description": "Gameplan id (UUID) from an earlier tool result"}


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    props: dict[str, Any]
    required: tuple[str, ...]
    method: str
    path: Callable[[dict[str, Any]], str]
    body: Callable[[dict[str, Any]], dict[str, Any] | None] = lambda a: None
    read_only: bool = True

    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.props,
                "required": list(self.required),
                "additionalProperties": False,
            },
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.read_only,
                "destructiveHint": False,
                "idempotentHint": self.read_only,
                "openWorldHint": False,
            },
        }


def _pick(a: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: a[k] for k in keys if k in a and a[k] is not None}


def _t(a: dict[str, Any]) -> str:
    return f"/t/{a['client_id']}"


def _r(a: dict[str, Any]) -> str:
    return f"/t/{a['client_id']}/returns/{a['return_id']}"


AMOUNTS = {
    "type": "object",
    "additionalProperties": S,
    "description": 'Field key to value, e.g. {"w2_wages": "120000.40"}. Keys come from the '
    "item's template in get_return. Values are decimal strings; text fields take text.",
}

TOOLS: tuple[Tool, ...] = (
    Tool(
        "whoami",
        "Who am I",
        "The signed-in Gameplan user and their firm roles.",
        {},
        (),
        "GET",
        lambda a: "/me",
    ),
    Tool(
        "list_clients",
        "List clients",
        "Clients (families and companies) the signed-in user can open, with their ids.",
        {},
        (),
        "GET",
        lambda a: "/tenants",
    ),
    Tool(
        "get_client",
        "Get client",
        "One client's settings: name, kind, SharePoint folder.",
        {"client_id": ID},
        ("client_id",),
        "GET",
        _t,
    ),
    Tool(
        "list_entities",
        "List entities",
        "A client's companies and entities (form, state, fiscal year end).",
        {"client_id": ID},
        ("client_id",),
        "GET",
        lambda a: f"{_t(a)}/entities",
    ),
    Tool(
        "list_taxpayers",
        "List taxpayers",
        "A client's individual taxpayers (filing status, state).",
        {"client_id": ID},
        ("client_id",),
        "GET",
        lambda a: f"{_t(a)}/taxpayers",
    ),
    Tool(
        "list_plans",
        "List tax plans",
        "A client's tax plans by year.",
        {"client_id": ID},
        ("client_id",),
        "GET",
        lambda a: f"{_t(a)}/plans",
    ),
    Tool(
        "get_plan_results",
        "Get tax plan results",
        "The latest calculation of a tax plan: federal and state tax by taxpayer and entity, "
        "with the authority for each line.",
        {"client_id": ID, "plan_id": ID},
        ("client_id", "plan_id"),
        "GET",
        lambda a: f"{_t(a)}/plans/{a['plan_id']}/calculation",
    ),
    Tool(
        "list_returns",
        "List tax returns",
        "A client's compliance returns (1040, 1065, 1120-S, 1120) by year and status.",
        {"client_id": ID},
        ("client_id",),
        "GET",
        lambda a: f"{_t(a)}/returns",
    ),
    Tool(
        "get_return",
        "Get return workpaper",
        "A return's workpaper: trial balance, adjusting entries, book-to-tax rows and M-1 for "
        "businesses; documents, keyed amounts and the pre-calculation for a 1040.",
        {"client_id": ID, "return_id": ID},
        ("client_id", "return_id"),
        "GET",
        _r,
    ),
    Tool(
        "get_cch_report",
        "Get CCH import report",
        "What the CCH .dat import holds for a 1040, what must be keyed by hand, and the "
        "year-over-year alerts against last year's CCH export.",
        {"client_id": ID, "return_id": ID},
        ("client_id", "return_id"),
        "GET",
        lambda a: f"{_r(a)}/cch",
    ),
    Tool(
        "list_binders",
        "List prep binders",
        "A 1040's prep binder versions and their build status.",
        {"client_id": ID, "return_id": ID},
        ("client_id", "return_id"),
        "GET",
        lambda a: f"{_r(a)}/binders",
    ),
    Tool(
        "add_document_item",
        "Add document to a 1040",
        'Add a document to a 1040\'s document list, e.g. item_key "w2", "int", "div", '
        '"k1", "mortgage" or "custom".',
        {
            "client_id": ID,
            "return_id": ID,
            "item_key": S,
            "name": S,
            "payer": S,
            "category": S,
        },
        ("client_id", "return_id", "item_key"),
        "POST",
        lambda a: f"{_r(a)}/items",
        lambda a: _pick(a, "item_key", "name", "payer", "category"),
        read_only=False,
    ),
    Tool(
        "update_document_item",
        "Key document amounts",
        "Key the amounts from a source document, set the payer, a note, or mark it received or "
        "reviewed. data replaces the item's keyed values, so send every field.",
        {
            "client_id": ID,
            "return_id": ID,
            "item_id": ID,
            "data": AMOUNTS,
            "payer": S,
            "note": S,
            "status": {"type": "string", "enum": ["requested", "received", "reviewed", "na"]},
        },
        ("client_id", "return_id", "item_id"),
        "PATCH",
        lambda a: f"{_r(a)}/items/{a['item_id']}",
        lambda a: _pick(a, "data", "payer", "note", "status"),
        read_only=False,
    ),
    Tool(
        "add_book_tax_row",
        "Add book-to-tax difference",
        "Add a book-to-tax difference to a business return's workpaper. Name the authority "
        "(Code section or regulation) for the treatment.",
        {
            "client_id": ID,
            "return_id": ID,
            "description": S,
            "kind": {"type": "string", "enum": ["temporary", "permanent"]},
            "m1_line": {"type": "string", "description": 'Schedule M-1 line, e.g. "5a"'},
            "m3_line": S,
            "amount": {"type": "string", "description": "Tax minus book, decimal string"},
            "authority": S,
            "note": S,
        },
        ("client_id", "return_id", "description", "kind", "m1_line", "amount", "authority"),
        "POST",
        lambda a: f"{_r(a)}/book-tax",
        lambda a: _pick(
            a, "description", "kind", "m1_line", "m3_line", "amount", "authority", "note"
        ),
        read_only=False,
    ),
    Tool(
        "update_book_tax_row",
        "Edit book-to-tax difference",
        "Change a book-to-tax row's amount, description, line, authority or note.",
        {
            "client_id": ID,
            "return_id": ID,
            "row_id": ID,
            "description": S,
            "m1_line": S,
            "amount": S,
            "authority": S,
            "note": S,
        },
        ("client_id", "return_id", "row_id"),
        "PATCH",
        lambda a: f"{_r(a)}/book-tax/{a['row_id']}",
        lambda a: _pick(a, "description", "m1_line", "amount", "authority", "note"),
        read_only=False,
    ),
    Tool(
        "build_binder",
        "Build prep binder",
        "Queue a new prep binder PDF for a 1040 (index, pre-calculation, documents). It copies "
        "to SharePoint when that is set up.",
        {"client_id": ID, "return_id": ID},
        ("client_id", "return_id"),
        "POST",
        lambda a: f"{_r(a)}/binders",
        lambda a: {},
        read_only=False,
    ),
)
BY_NAME = {t.name: t for t in TOOLS}


def _base_url(request: Request) -> str:
    s = get_settings()
    if s.public_api_url:
        return s.public_api_url
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{proto}://{request.headers.get('host', request.url.netloc)}"


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request) -> dict[str, Any]:
    """RFC 9728 metadata: Claude signs in through the firm's Entra tenant."""
    s = get_settings()
    scope = s.mcp_oauth_scope or (
        f"{s.entra_api_audience}/.default" if s.entra_api_audience else ""
    )
    return {
        "resource": f"{_base_url(request)}/mcp",
        "authorization_servers": [f"https://login.microsoftonline.com/{s.entra_tenant_id}/v2.0"],
        "scopes_supported": [scope] if scope else [],
        "bearer_methods_supported": ["header"],
        "resource_name": "Edler Zain Gameplan",
    }


def _unauthorized(request: Request) -> Response:
    meta = f"{_base_url(request)}/.well-known/oauth-protected-resource"
    return JSONResponse(
        {"detail": "Sign in required"},
        status_code=401,
        headers={"WWW-Authenticate": f'Bearer resource_metadata="{meta}"'},
    )


def _rpc_error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _detail(r: httpx.Response) -> str:
    try:
        d = r.json().get("detail")
    except (ValueError, AttributeError):
        d = None
    if isinstance(d, list):  # validation errors: keep the message, never echo the input
        d = "; ".join(
            f"{'.'.join(str(x) for x in e.get('loc', [])[1:])}: {e.get('msg')}" for e in d
        )
    return str(d or r.reason_phrase)


async def _call(request: Request, token: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = BY_NAME.get(name)
    if tool is None:
        return {"content": [{"type": "text", "text": f"Unknown tool {name}"}], "isError": True}
    unknown = set(args) - set(tool.props)
    missing = [k for k in tool.required if not args.get(k)]
    if unknown or missing:
        msg = "; ".join(
            x
            for x in (
                f"unknown arguments: {', '.join(sorted(unknown))}" if unknown else "",
                f"missing: {', '.join(missing)}" if missing else "",
            )
            if x
        )
        return {"content": [{"type": "text", "text": msg}], "isError": True}
    for k, v in args.items():
        if k.endswith("_id") and not isinstance(v, str):
            return {"content": [{"type": "text", "text": f"{k} must be a string"}], "isError": True}
    transport = httpx.ASGITransport(app=request.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gameplan.internal") as c:
        r = await c.request(
            tool.method,
            tool.path(args),
            json=tool.body(args),
            headers={"Authorization": f"Bearer {token}", "X-Gameplan-Client": "mcp"},
        )
    if r.status_code >= 400:
        text = f"Gameplan returned {r.status_code}: {_detail(r)}"
        return {"content": [{"type": "text", "text": text}], "isError": True}
    data: Any = r.json() if r.content else {"ok": True}
    out: dict[str, Any] = {"content": [{"type": "text", "text": json.dumps(data, default=str)}]}
    if isinstance(data, dict):
        out["structuredContent"] = data
    else:
        out["structuredContent"] = {"items": data}
    return out


async def _handle(request: Request, token: str, msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Bad request")
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:  # notification
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        result: dict[str, Any] = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [t.schema() for t in TOOLS]}
    elif method == "tools/call":
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _rpc_error(rid, -32602, "arguments must be an object")
        result = await _call(request, token, str(params.get("name", "")), args)
    else:
        return _rpc_error(rid, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": rid, "result": result}


@router.post("/mcp")
async def mcp(request: Request) -> Response:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return _unauthorized(request)
    token = auth[7:].strip()
    try:
        await run_in_threadpool(current_principal, request, _Creds(token))  # type: ignore[arg-type]
    except HTTPException:  # invalid or expired token: same answer as no token
        return _unauthorized(request)
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400)
    if isinstance(payload, list):
        replies = [x for x in [await _handle(request, token, m) for m in payload] if x]
        return JSONResponse(replies) if replies else Response(status_code=202)
    reply = await _handle(request, token, payload)
    return JSONResponse(reply) if reply else Response(status_code=202)


@router.get("/mcp")
def mcp_get() -> Response:
    """No server-sent event stream: this server answers each POST directly."""
    return Response(status_code=405, headers={"Allow": "POST"})


@router.delete("/mcp")
def mcp_delete() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})


@dataclass
class _Creds:
    credentials: str
    scheme: str = "Bearer"
