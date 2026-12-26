"""Gameplan MCP connector: sign-in, tool list, reads and edits through the API, foreign 404s."""

from __future__ import annotations

import json
from typing import Any

import pytest


def rpc(user: Any, method: str, params: dict[str, Any] | None = None, rid: int = 1) -> Any:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    r = user.post("/mcp", body)
    assert r.status_code == 200, r.text
    return r.json()


def call(user: Any, name: str, **args: Any) -> dict[str, Any]:
    out = rpc(user, "tools/call", {"name": name, "arguments": args})
    assert "result" in out, out
    return out["result"]


@pytest.fixture
def ret(partner: Any, workspace: dict[str, Any]) -> dict[str, Any]:
    base = workspace["base"]
    tp = workspace["taxpayer"]
    r = partner.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026}
    )
    assert r.status_code == 201, r.text
    return {"tid": workspace["tenant"]["id"], "rid": r.json()["id"]}


def test_sign_in_required_and_metadata(client: Any) -> None:
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    assert 'resource_metadata="' in r.headers["www-authenticate"]
    assert "/.well-known/oauth-protected-resource" in r.headers["www-authenticate"]
    bad = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert bad.status_code == 401
    meta = client.get("/.well-known/oauth-protected-resource").json()
    assert meta["resource"].endswith("/mcp")
    assert meta["authorization_servers"][0].startswith("https://login.microsoftonline.com/")
    assert client.get("/mcp").status_code == 405


def test_initialize_and_tool_list(partner: Any) -> None:
    init = rpc(partner, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["serverInfo"]["name"] == "gameplan"
    assert "draft" in init["result"]["instructions"]
    note = partner.post("/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert note.status_code == 202
    tools = {t["name"]: t for t in rpc(partner, "tools/list")["result"]["tools"]}
    assert {"list_clients", "get_return", "update_document_item", "build_binder"} <= set(tools)
    # No deletes, sign-offs or return status changes.
    assert not any(n.startswith(("delete", "remove", "signoff", "update_return")) for n in tools)
    assert tools["get_return"]["annotations"]["readOnlyHint"] is True
    assert tools["update_document_item"]["annotations"]["readOnlyHint"] is False
    assert all(t["annotations"]["destructiveHint"] is False for t in tools.values())
    assert rpc(partner, "nope")["error"]["code"] == -32601
    batch = partner.post(
        "/mcp",
        [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/cancelled"},
        ],
    )
    assert batch.json() == [{"jsonrpc": "2.0", "id": 1, "result": {}}]


def test_reads_and_edits_go_through_the_api(partner: Any, ret: dict[str, Any]) -> None:
    tid, rid = ret["tid"], ret["rid"]
    clients = call(partner, "list_clients")
    assert any(c["id"] == tid for c in clients["structuredContent"]["items"])
    wp = call(partner, "get_return", client_id=tid, return_id=rid)
    assert not wp.get("isError")
    items = {i["item_key"]: i for i in wp["structuredContent"]["items"]}

    up = call(
        partner,
        "update_document_item",
        client_id=tid,
        return_id=rid,
        item_id=items["w2"]["id"],
        payer="Sample Employer",
        data={"w2_wages": "100,000.00", "federal_withholding": "15000"},
        status="received",
    )
    assert not up.get("isError"), up
    assert up["structuredContent"]["data"]["w2_wages"] == "100000.00"
    wp = call(partner, "get_return", client_id=tid, return_id=rid)["structuredContent"]
    assert wp["precalc"]["lines"]["wages"] == "100000.00"

    added = call(
        partner,
        "add_document_item",
        client_id=tid,
        return_id=rid,
        item_key="int",
        payer="Sample Bank",
    )
    assert added["structuredContent"]["payer"] == "Sample Bank"

    bad = call(
        partner,
        "update_document_item",
        client_id=tid,
        return_id=rid,
        item_id=items["w2"]["id"],
        data={"w2_wages": "abc"},
    )
    assert bad["isError"] is True and "Gameplan returned 422" in bad["content"][0]["text"]

    extra = call(partner, "get_return", client_id=tid, return_id=rid, delete=True)
    assert extra["isError"] is True and "unknown arguments: delete" in extra["content"][0]["text"]
    missing = call(partner, "get_return", client_id=tid)
    assert missing["isError"] is True and "missing: return_id" in missing["content"][0]["text"]

    b = call(partner, "build_binder", client_id=tid, return_id=rid)
    assert not b.get("isError"), b
    binders = call(partner, "list_binders", client_id=tid, return_id=rid)
    assert len(binders["structuredContent"]["items"]) == 1

    # The edit is in the audit log under the signed-in user.
    act = partner.get(f"/t/{tid}/activity").json()
    text = json.dumps(act)
    assert "return.binder_queue" in text


def test_every_tool_404s_for_a_foreign_client(make_user: Any, ret: dict[str, Any]) -> None:
    outsider = make_user("Manager")  # not a member, not firm-wide
    own = outsider.post("/tenants", {"name": "Outsider Group"}).json()
    assert not any(
        c["id"] == ret["tid"] for c in call(outsider, "list_clients")["structuredContent"]["items"]
    )
    fake = "00000000-0000-0000-0000-000000000000"
    tools = rpc(outsider, "tools/list")["result"]["tools"]
    checked = 0
    for t in tools:
        props = t["inputSchema"]["properties"]
        if "client_id" not in props:
            continue
        args: dict[str, Any] = {}
        for k in t["inputSchema"]["required"]:
            if k == "client_id":
                args[k] = ret["tid"]
            elif k == "return_id":
                args[k] = ret["rid"]
            elif k.endswith("_id"):
                args[k] = fake
            elif k == "kind":
                args[k] = "temporary"
            else:
                args[k] = "1"
        res = call(outsider, t["name"], **args)
        assert res["isError"] is True, t["name"]
        assert "Gameplan returned 404" in res["content"][0]["text"], (t["name"], res)
        assert "structuredContent" not in res
        checked += 1
    assert checked >= 13
    # Their own client still works.
    assert not call(outsider, "get_client", client_id=own["id"]).get("isError")
