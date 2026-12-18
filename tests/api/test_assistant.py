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
                        "propose_set_inputs",
                        {
                            "summary": "Add interest income",
                            "values": [
                                {
                                    "scope": "taxpayer",
                                    "taxpayer_id": tp,
                                    "key": "interest_income",
                                    "amount": "4321.00",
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
                    tool_use("b", "propose_update_entity", {"summary": "x", "entity_id": "x"}),
                    tool_use("c", "propose_override", {"summary": "x"}),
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
        "entity_id": sample["entity"],
        "sstb": True,
    }
    fake = claude(
        [
            lambda kw: {
                "content": [tool_use("v1", "propose_update_entity", proposal)],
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
                "content": [tool_use("p1", "propose_update_entity", proposal)],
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
                    tool_use("o1", "propose_set_inputs", {"summary": "Basis", "values": [value]})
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
