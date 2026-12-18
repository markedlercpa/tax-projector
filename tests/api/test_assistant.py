"""Plan assistant: a scripted stand-in for Claude drives the tool loop. Nothing calls Anthropic."""

import json
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from tests.api.test_plan import sample  # noqa: F401  (fixture)

Script = Callable[[dict[str, Any]], dict[str, Any]]


class FakeClaude:
    """Answers each request with the next scripted reply and records what was sent."""

    def __init__(self, replies: list[Script]):
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw: Any) -> Any:
        self.requests.append(json.loads(json.dumps(kw, default=str)))
        reply = self.replies.pop(0)(kw)
        msg = SimpleNamespace(
            content=reply["content"],
            stop_reason=reply["stop_reason"],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            _request_id="req_test",
        )

        class _Ctx:
            def __enter__(self) -> Any:
                return SimpleNamespace(get_final_message=lambda: msg)

            def __exit__(self, *a: Any) -> None:
                return None

        return _Ctx()


def tool_use(id_: str, name: str, inp: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def say(text: str) -> Script:
    return lambda kw: {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[list[Script]], FakeClaude]]:
    from app.services import assistant

    made: list[FakeClaude] = []

    def _make(replies: list[Script]) -> FakeClaude:
        fake = FakeClaude(replies)
        made.append(fake)
        monkeypatch.setattr(assistant, "client_factory", lambda: fake)
        return fake

    monkeypatch.setattr(assistant, "configured", lambda: True)
    yield _make


def _url(s: dict[str, Any]) -> str:
    return f"{s['base']}/plans/{s['plan']}/assistant"


def partner_tp_name(user: Any, s: dict[str, Any]) -> str:
    return str(
        next(t for t in user.get(f"{s['base']}/taxpayers").json() if t["id"] == s["taxpayer"])[
            "display_name"
        ]
    )


def _tool_results(req: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for m in req["messages"]:
        if m["role"] == "user":
            for b in m["content"]:
                if b.get("type") == "tool_result":
                    out[b["tool_use_id"]] = b
    return out


def test_not_configured(partner: Any, sample: dict[str, Any]) -> None:  # noqa: F811
    r = partner.get(_url(sample)).json()
    assert r["configured"] is False and r["messages"] == []
    assert partner.post(f"{_url(sample)}/messages", {"text": "hi"}).status_code == 503


def test_read_propose_apply(partner: Any, sample: dict[str, Any], claude: Any) -> None:  # noqa: F811
    url = _url(sample)
    partner.delete(url)
    tp = sample["taxpayer"]
    fake = claude(
        [
            lambda kw: {
                "content": [
                    {"type": "thinking", "thinking": "", "signature": "sig"},
                    tool_use("t1", "get_plan_overview", {}),
                    tool_use(
                        "t2",
                        "propose_changes",
                        {
                            "summary": "Add interest income",
                            "changes": [
                                {
                                    "op": "set_inputs",
                                    "args": {
                                        "values": [
                                            {
                                                "scope": "taxpayer",
                                                "taxpayer_id": tp,
                                                "key": "interest_income",
                                                "amount": "4321.00",
                                            }
                                        ]
                                    },
                                }
                            ],
                        },
                    ),
                ],
                "stop_reason": "tool_use",
            },
            say("Proposed interest income of $4,321. It waits for Apply."),
        ]
    )
    r = partner.post(f"{url}/messages", {"text": "Add $4,321 of interest income"})
    assert r.status_code == 202
    thread = partner.get(url).json()
    assert thread["status"] == "idle" and thread["error"] == ""
    kinds = [(m["role"], m["type"]) for m in thread["messages"]]
    assert kinds == [("user", "text"), ("assistant", "proposal"), ("assistant", "text")]
    prop = thread["messages"][1]
    assert prop["status"] == "pending" and prop["changes"][0]["after"] == "4321.00"
    assert prop["changes"][0]["before"] is None
    assert prop["changes"][0]["label"].startswith(f"{partner_tp_name(partner, sample)}: ")

    # The request carried the firm rules, tools and the overview back to Claude.
    req0, req1 = fake.requests
    assert req0["model"] == "claude-opus-5-5" and req0["thinking"] == {"type": "adaptive"}
    assert req0["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in req0["betas"]
    assert "Cite authority" in req0["system"][0]["text"]
    assert all(t["eager_input_streaming"] for t in req0["tools"])
    results = _tool_results(req1)
    assert "Sample Holdings Group" in results["t1"]["content"]
    assert '"trace"' not in results["t1"]["content"]
    assert "nothing has changed yet" in results["t2"]["content"]
    # The thinking block went back unchanged.
    assert req1["messages"][1]["content"][0] == {
        "type": "thinking",
        "thinking": "",
        "signature": "sig",
    }

    # Nothing changed until Apply.
    inputs = partner.get(f"{sample['base']}/plans/{sample['plan']}/inputs").json()["values"]
    assert not [v for v in inputs if v["key"] == "interest_income" and v["taxpayer_id"] == tp]
    applied = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert applied["status"] == "applied"
    inputs = partner.get(f"{sample['base']}/plans/{sample['plan']}/inputs").json()["values"]
    v = next(v for v in inputs if v["key"] == "interest_income" and v["taxpayer_id"] == tp)
    assert v["amount"] == "4321.00"
    assert partner.post(f"{url}/proposals/{prop['id']}/apply").status_code == 409
    acts = [a["action"] for a in partner.get(f"{sample['base']}/activity").json()]
    assert "assistant.apply" in acts and "plan_input.set" in acts

    # The next message tells Claude what was applied.
    fake = claude([say("Done.")])
    partner.post(f"{url}/messages", {"text": "Thanks"})
    last = fake.requests[0]["messages"][-1]["content"]
    assert "proposal 1 (Add interest income): applied" in last[0]["text"]
    msgs = partner.get(url).json()["messages"]
    assert not any("Status updates" in m.get("text", "") for m in msgs)

    # Clean up the input for other tests.
    partner.put(
        f"{sample['base']}/plans/{sample['plan']}/inputs",
        {"values": [{"scope": "taxpayer", "taxpayer_id": tp, "key": "interest_income"}]},
    )
    assert partner.delete(url).status_code == 204
    assert partner.get(url).json()["messages"] == []


def test_bad_input_and_unknown_ids_are_tool_errors(
    partner: Any,
    sample: dict[str, Any],  # noqa: F811
    claude: Any,
) -> None:
    url = _url(sample)
    partner.delete(url)
    fake = claude(
        [
            lambda kw: {
                "content": [
                    tool_use("a", "get_projections", {"entity_id": "not-an-id"}),
                    tool_use(
                        "b",
                        "propose_changes",
                        {
                            "summary": "x",
                            "changes": [
                                {"op": "update_entity", "args": {"entity_id": "x", "sstb": True}}
                            ],
                        },
                    ),
                    tool_use(
                        "c",
                        "propose_changes",
                        {"summary": "x", "changes": [{"op": "add_override", "args": {}}]},
                    ),
                    tool_use("d", "delete_everything", {}),
                ],
                "stop_reason": "tool_use",
            },
            say("Those failed."),
        ]
    )
    partner.post(f"{url}/messages", {"text": "go"})
    res = _tool_results(fake.requests[1])
    assert all(res[k]["is_error"] for k in "abcd")
    assert "Unknown tool" in res["d"]["content"]
    thread = partner.get(url).json()
    assert [m["type"] for m in thread["messages"]] == ["text", "text"]
    partner.delete(url)


def test_viewer_cannot_propose_and_others_cannot_apply(
    partner: Any,
    make_user: Any,
    sample: dict[str, Any],  # noqa: F811
    claude: Any,
) -> None:
    url = _url(sample)
    viewer = make_user("Viewer")
    partner.post(f"{sample['base']}/members", {"email": viewer.email, "plan_role": "viewer"})
    proposal = {
        "summary": "Mark SSTB",
        "changes": [{"op": "update_entity", "args": {"entity_id": sample["entity"], "sstb": True}}],
    }
    fake = claude(
        [
            lambda kw: {
                "content": [tool_use("v1", "propose_changes", proposal)],
                "stop_reason": "tool_use",
            },
            say("You cannot change that."),
        ]
    )
    assert viewer.post(f"{url}/messages", {"text": "make it SSTB"}).status_code == 202
    res = _tool_results(fake.requests[1])["v1"]
    assert res["is_error"] and "role" in res["content"]
    assert viewer.get(url).json()["can_edit"] is False

    # A partner's proposal belongs to the partner's thread.
    partner.delete(url)
    claude(
        [
            lambda kw: {
                "content": [tool_use("p1", "propose_changes", proposal)],
                "stop_reason": "tool_use",
            },
            say("Proposed."),
        ]
    )
    partner.post(f"{url}/messages", {"text": "make it SSTB"})
    prop = next(m for m in partner.get(url).json()["messages"] if m["type"] == "proposal")
    assert [(c["before"], c["after"]) for c in prop["changes"]] == [("False", "True")]
    assert viewer.post(f"{url}/proposals/{prop['id']}/apply").status_code == 404
    assert partner.post(f"{url}/proposals/{prop['id']}/reject").json()["status"] == "rejected"
    ent = partner.get(f"{sample['base']}/entities/{sample['entity']}").json()
    assert ent["sstb"] is False
    partner.delete(url)
    viewer.delete(url)


def test_failed_apply_is_recorded(partner: Any, workspace: dict[str, Any], claude: Any) -> None:
    base, plan = workspace["base"], workspace["plan"]["id"]
    url = f"{base}/plans/{plan}/assistant"
    other = partner.post(f"{base}/entities", {"legal_name": "Unowned Co", "fye_month": 12}).json()
    value = {
        "scope": "owner",
        "taxpayer_id": workspace["taxpayer"]["id"],
        "entity_id": other["id"],
        "key": "beginning_basis",
        "amount": "1000.00",
    }
    claude(
        [
            lambda kw: {
                "content": [
                    tool_use(
                        "o1",
                        "propose_changes",
                        {
                            "summary": "Basis",
                            "changes": [{"op": "set_inputs", "args": {"values": [value]}}],
                        },
                    )
                ],
                "stop_reason": "tool_use",
            },
            say("Proposed."),
        ]
    )
    partner.post(f"{url}/messages", {"text": "x"})
    msgs = partner.get(url).json()["messages"]
    prop = next(m for m in msgs if m["type"] == "proposal")
    out = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert out["status"] == "failed" and "does not own" in out["error"]
    vals = partner.get(f"{base}/plans/{plan}/inputs").json()["values"]
    assert vals == []


def test_api_error_shows_in_chat(
    partner: Any,
    sample: dict[str, Any],  # noqa: F811
    claude: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import anthropic

    from app.services import assistant

    url = _url(sample)
    partner.delete(url)

    def boom() -> Any:
        raise anthropic.APIConnectionError(
            request=__import__("httpx2").Request("POST", "https://x")
        )

    monkeypatch.setattr(assistant, "client_factory", boom)
    partner.post(f"{url}/messages", {"text": "hi"})
    t = partner.get(url).json()
    assert t["status"] == "error" and "reach Anthropic" in t["error"]
    partner.delete(url)


def test_thread_goes_with_plan(partner: Any, workspace: dict[str, Any], claude: Any) -> None:
    url = f"{workspace['base']}/plans/{workspace['plan']['id']}/assistant"
    claude([say("Hello.")])
    partner.post(f"{url}/messages", {"text": "hi"})
    assert len(partner.get(url).json()["messages"]) == 2
    assert partner.delete(f"{workspace['base']}/plans/{workspace['plan']['id']}").status_code == 204


def _propose(claude: Any, changes: list[dict[str, Any]], summary: str = "Batch") -> Any:
    return claude(
        [
            lambda kw: {
                "content": [
                    tool_use("c1", "propose_changes", {"summary": summary, "changes": changes})
                ],
                "stop_reason": "tool_use",
            },
            say("Proposed."),
        ]
    )


def _last_proposal(user: Any, url: str) -> dict[str, Any]:
    msgs = user.get(url).json()["messages"]
    return next(m for m in reversed(msgs) if m["type"] == "proposal")


def test_batch_with_refs_builds_structure(
    partner: Any, workspace: dict[str, Any], claude: Any
) -> None:
    base, plan = workspace["base"], workspace["plan"]["id"]
    url = f"{base}/plans/{plan}/assistant"
    tp = workspace["taxpayer"]["id"]
    fake = _propose(
        claude,
        [
            {
                "op": "add_entity",
                "ref": "hold",
                "args": {"legal_name": "Zeta Holdings LLC", "return_form": "1065"},
            },
            {
                "op": "add_outside_owner",
                "ref": "inv",
                "args": {"name": "Kappa Media Inc", "owner_type": "corporation"},
            },
            {
                "op": "add_ownership",
                "args": {
                    "owner_taxpayer_id": tp,
                    "owned_entity_id": "ref:hold",
                    "profit_pct": "60",
                },
            },
            {
                "op": "add_ownership",
                "args": {
                    "owner_outside_id": "ref:inv",
                    "owned_entity_id": "ref:hold",
                    "profit_pct": "40",
                },
            },
            {
                "op": "set_inputs",
                "args": {
                    "values": [
                        {
                            "scope": "entity",
                            "entity_id": "ref:hold",
                            "key": "sec179_elected",
                            "amount": "1000.00",
                        }
                    ]
                },
            },
        ],
    )
    partner.post(f"{url}/messages", {"text": "Add the holding company"})
    res = _tool_results(fake.requests[1])["c1"]
    assert not res.get("is_error"), res["content"]
    prop = _last_proposal(partner, url)
    labels = [c["label"] for c in prop["changes"]]
    assert "Add entity Zeta Holdings LLC" in labels
    assert "Kappa Media Inc owns Zeta Holdings LLC" in labels
    s = partner.get(f"{base}/structure").json()
    assert not any(e["legal_name"] == "Zeta Holdings LLC" for e in s["entities"])
    out = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert out["status"] == "applied", out
    s = partner.get(f"{base}/structure").json()
    hold = next(e for e in s["entities"] if e["legal_name"] == "Zeta Holdings LLC")
    inv = next(x for x in s["outside_owners"] if x["name"] == "Kappa Media Inc")
    shares = {
        o["owner_id"]: o["profit_pct"] for o in s["ownership"] if o["owned_entity_id"] == hold["id"]
    }
    assert set(shares) == {tp, inv["id"]}


def test_failed_batch_changes_nothing(partner: Any, workspace: dict[str, Any], claude: Any) -> None:
    base, plan = workspace["base"], workspace["plan"]["id"]
    url = f"{base}/plans/{plan}/assistant"
    _propose(
        claude,
        [
            {"op": "add_outside_owner", "ref": "x", "args": {"name": "Lambda Partners LP"}},
            # The entity is already 100% owned, so this share fails and the whole batch rolls back.
            {
                "op": "add_ownership",
                "args": {
                    "owner_outside_id": "ref:x",
                    "owned_entity_id": workspace["entity"]["id"],
                    "profit_pct": "10",
                },
            },
        ],
    )
    partner.post(f"{url}/messages", {"text": "x"})
    prop = _last_proposal(partner, url)
    out = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert out["status"] == "failed" and "100%" in out["error"]
    assert partner.get(f"{base}/structure").json()["outside_owners"] == []


def test_unknown_ref_and_op_are_tool_errors(
    partner: Any, workspace: dict[str, Any], claude: Any
) -> None:
    url = f"{workspace['base']}/plans/{workspace['plan']['id']}/assistant"
    fake = claude(
        [
            lambda kw: {
                "content": [
                    tool_use(
                        "a",
                        "propose_changes",
                        {
                            "summary": "x",
                            "changes": [
                                {
                                    "op": "add_ownership",
                                    "args": {
                                        "owner_outside_id": "ref:nope",
                                        "owned_entity_id": workspace["entity"]["id"],
                                        "profit_pct": "1",
                                    },
                                }
                            ],
                        },
                    ),
                    tool_use(
                        "b",
                        "propose_changes",
                        {"summary": "x", "changes": [{"op": "delete_entity", "args": {}}]},
                    ),
                    tool_use(
                        "c",
                        "propose_changes",
                        {
                            "summary": "x",
                            "changes": [
                                {"op": "update_plan", "ref": "p", "args": {"basis": "Cash"}}
                            ],
                        },
                    ),
                ],
                "stop_reason": "tool_use",
            },
            say("Failed."),
        ]
    )
    partner.post(f"{url}/messages", {"text": "x"})
    res = _tool_results(fake.requests[1])
    assert "Unknown ref" in res["a"]["content"]
    assert "unknown op" in res["b"]["content"]
    assert "ref" in res["c"]["content"] and all(res[k]["is_error"] for k in "abc")


def test_books_from_trial_balance(partner: Any, workspace: dict[str, Any], claude: Any) -> None:
    base, plan = workspace["base"], workspace["plan"]["id"]
    url = f"{base}/plans/{plan}/assistant"
    eid = workspace["entity"]["id"]

    def side(dr: str = "0", cr: str = "0") -> dict[str, str]:
        return {"debit": dr, "credit": cr}

    rows = [
        {
            "account": "Checking",
            "acct_type": "Bank",
            "py_fye": side("50000.00"),
            "py_ytd": side("45000.00"),
            "cy_ytd": side("60000.00"),
        },
        {
            "account": "Sales",
            "acct_type": "Income",
            "py_fye": side(cr="50000.00"),
            "py_ytd": side(cr="45000.00"),
            "cy_ytd": side(cr="60000.00"),
        },
    ]
    _propose(
        claude,
        [
            {"op": "update_entity", "args": {"entity_id": eid, "books_source": "import"}},
            {
                "op": "enter_trial_balance",
                "ref": "tb",
                "args": {"entity_id": eid, "file_name": "Synthetic TB.xlsx", "rows": rows},
            },
            {"op": "accept_mapping_suggestions", "args": {"entity_id": eid}},
            {"op": "commit_books", "args": {"batch_id": "ref:tb"}},
            {"op": "run_calculation", "args": {}},
        ],
        "Load books from Synthetic TB.xlsx",
    )
    partner.post(f"{url}/messages", {"text": "Load the TB"})
    prop = _last_proposal(partner, url)
    assert any("Synthetic TB.xlsx" in c["label"] for c in prop["changes"])
    out = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert out["status"] == "applied", out
    batches = partner.get(f"{base}/plans/{plan}/batches").json()
    assert batches[0]["status"] == "committed" and batches[0]["source"] == "import"
    assert partner.get(f"{base}/plans/{plan}/calculation").status_code == 200


def _pdf() -> bytes:
    return b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _xlsx() -> bytes:
    import io

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "TB"
    ws.append(["Account", "Debit", "Credit"])
    ws.append(["Checking", 60000, None])
    ws.append(["Sales", None, 60000])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_attach_files(partner: Any, workspace: dict[str, Any], claude: Any) -> None:
    url = f"{workspace['base']}/plans/{workspace['plan']['id']}/assistant"

    def up(name: str, data: bytes) -> Any:
        return partner.post(f"{url}/files", params={"name": name}, content=data)

    pdf = up("Synthetic Return.pdf", _pdf())
    assert pdf.status_code == 201, pdf.text
    assert pdf.json()["kind"] == "pdf"
    xl = up("Synthetic TB.xlsx", _xlsx()).json()
    assert xl["kind"] == "text"
    png = up("shot.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32).json()
    assert png["kind"] == "image"
    assert up("run.exe", b"MZ\x90\x00").status_code == 415
    assert up("old.xls", b"\xd0\xcf\x11\xe0" + b"0" * 10).status_code == 415
    assert up("big.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024)).status_code == 413
    assert up("empty.txt", b"").status_code == 422

    t = partner.get(url).json()
    assert [f["name"] for f in t["pending_files"]] == [
        "Synthetic Return.pdf",
        "Synthetic TB.xlsx",
        "shot.png",
    ]
    assert partner.delete(f"{url}/files/{png['id']}").status_code == 204

    fake = claude([say("I read both files.")])
    r = partner.post(
        f"{url}/messages", {"text": "Use these", "file_ids": [pdf.json()["id"], xl["id"]]}
    )
    assert r.status_code == 202, r.text
    sent = fake.requests[0]["messages"][-1]["content"]
    doc = next(b for b in sent if b.get("type") == "document" and b["source"]["type"] == "base64")
    assert (
        doc["source"]["media_type"] == "application/pdf" and doc["title"] == "Synthetic Return.pdf"
    )
    sheet = next(b for b in sent if b.get("type") == "document" and b["source"]["type"] == "text")
    assert "## Sheet: TB" in sheet["source"]["data"] and "Checking,60000" in sheet["source"]["data"]
    assert sent[-1]["cache_control"] == {"type": "ephemeral"}

    t = partner.get(url).json()
    assert t["pending_files"] == []
    assert t["messages"][0]["type"] == "files" and len(t["messages"][0]["files"]) == 2
    got = partner.get(f"{url}/files/{xl['id']}")
    assert got.status_code == 200 and got.content.startswith(b"PK")
    assert partner.get(f"{url}/files/{pdf.json()['id']}").content == _pdf()
    assert partner.delete(f"{url}/files/{xl['id']}").status_code == 409
    assert partner.post(f"{url}/messages", {"text": "", "file_ids": []}).status_code == 422


def test_files_are_private_to_the_chat(
    partner: Any, make_user: Any, workspace: dict[str, Any]
) -> None:
    url = f"{workspace['base']}/plans/{workspace['plan']['id']}/assistant"
    f = partner.post(f"{url}/files", params={"name": "a.csv"}, content=b"a,b\n1,2\n").json()
    other = make_user("Partner", "Admin")
    assert other.get(f"{url}/files/{f['id']}").status_code == 404
    assert other.delete(f"{url}/files/{f['id']}").status_code == 404


def test_assets_and_multiyear_from_chat(
    partner: Any, workspace: dict[str, Any], claude: Any
) -> None:
    base, plan = workspace["base"], workspace["plan"]["id"]
    url = f"{base}/plans/{plan}/assistant"
    eid = partner.post(
        f"{base}/entities",
        {"legal_name": "Lambda Tools LLC", "return_form": "1120-S", "fye_month": 12,
         "books_source": "manual"},
    ).json()["id"]  # fmt: skip
    fake = _propose(
        claude,
        [
            {
                "op": "add_asset",
                "ref": "truck",
                "args": {
                    "entity_id": eid,
                    "description": "Box truck",
                    "class_key": "comp_5",
                    "cost": "60000",
                    "placed_in_service": "2026-02-01",
                },
            },
            {"op": "update_asset", "args": {"asset_id": "ref:truck", "sec179": "20000"}},
            {
                "op": "set_multiyear",
                "args": {
                    "years": 5,
                    "growth": [{"revenue_pct": "4"}] * 4,
                    "exit": {
                        "enabled": True,
                        "year": 2029,
                        "entity_id": eid,
                        "kind": "asset",
                        "price": "900000",
                    },
                },
            },
            {"op": "run_multiyear", "args": {}},
        ],
    )
    partner.post(f"{url}/messages", {"text": "Add the truck and model a 2029 sale"})
    res = _tool_results(fake.requests[1])["c1"]
    assert not res.get("is_error"), res["content"]
    prop = _last_proposal(partner, url)
    out = partner.post(f"{url}/proposals/{prop['id']}/apply").json()
    assert out["status"] == "applied", out
    a = partner.get(f"{base}/entities/{eid}/assets").json()
    assert a[0]["description"] == "Box truck" and a[0]["sec179"] == "20000.00"
    my = partner.get(f"{base}/plans/{plan}/multiyear").json()
    assert my["result"]["exit"]["year"] == 2029 and my["result"]["exit"]["kind"] == "asset"
    bad = _propose(claude, [{"op": "add_asset", "args": {"entity_id": eid, "description": "X",
        "class_key": "nope", "cost": "1", "placed_in_service": "2026-01-01"}}])  # fmt: skip
    partner.post(f"{url}/messages", {"text": "Add X"})
    assert _tool_results(bad.requests[1])["c1"]["is_error"]
