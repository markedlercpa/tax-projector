"""Deal assistant: a scripted stand-in for Claude. Nothing calls Anthropic. Synthetic data."""

from typing import Any

from tests.api.test_assistant import FakeClaude, _tool_results, claude, say, tool_use  # noqa: F401
from tests.api.test_deals import _sell_deal


def _propose(changes: list[dict[str, Any]], summary: str = "Deal update") -> Any:
    return lambda kw: {
        "content": [
            tool_use("t1", "get_deal", {}),
            tool_use("t2", "propose_deal_changes", {"summary": summary, "changes": changes}),
        ],
        "stop_reason": "tool_use",
    }


def test_deal_assistant_reads_proposes_applies(
    partner: Any,
    workspace: dict[str, Any],
    claude: Any,  # noqa: F811
) -> None:
    d = _sell_deal(partner, workspace)
    url = f"/t/{d['id']}/assistant"
    fake: FakeClaude = claude(
        [
            _propose(
                [
                    {"op": "update_deal", "args": {"stage": "loi", "terms": {"price": "2000000"}}},
                    {
                        "op": "add_request",
                        "args": {"category": "Tax", "request": "Federal returns, three years"},
                    },
                    {"op": "take_snapshot", "args": {"label": "LOI"}},
                ],
                "Move to LOI at $2.0M",
            ),
            say("Proposed the LOI update. It waits for Apply."),
        ]
    )
    r = partner.post(f"{url}/messages", {"text": "We signed the LOI at $2M"})
    assert r.status_code == 202, r.text
    t = partner.get(url).json()
    assert t["status"] == "idle" and t["error"] == "", t
    prop = next(m for m in t["messages"] if m["type"] == "proposal")
    labels = [c["label"] for c in prop["changes"]]
    assert "Stage" in labels and "Terms: price" in labels
    stage = next(c for c in prop["changes"] if c["label"] == "Stage")
    assert (stage["before"], stage["after"]) == ("readiness", "loi")
    # Deal prompt and tools were sent, not the plan ones.
    req = fake.requests[0]
    assert "deal assistant" in req["system"][0]["text"]
    assert {x["name"] for x in req["tools"]} >= {"get_deal_qofe", "propose_deal_changes"}
    assert "get_plan_overview" not in {x["name"] for x in req["tools"]}
    got = _tool_results(fake.requests[1])
    assert not got["t1"].get("is_error") and "Project Sample Sale" in got["t1"]["content"]
    # Nothing changed until Apply.
    assert partner.get(f"/t/{d['id']}/deal").json()["stage"] == "readiness"
    r = partner.post(f"{url}/proposals/{prop['id']}/apply")
    assert r.status_code == 200 and r.json()["status"] == "applied", r.text
    deal = partner.get(f"/t/{d['id']}/deal").json()
    assert deal["stage"] == "loi" and deal["terms"]["price"] == "2000000"
    reqs = partner.get(f"/t/{d['id']}/deal/requests").json()["requests"]
    assert [x["request"] for x in reqs] == ["Federal returns, three years"]
    assert [s["label"] for s in partner.get(f"/t/{d['id']}/deal/snapshots").json()] == ["LOI"]


def test_deal_assistant_rejects_bad_changes(
    partner: Any,
    workspace: dict[str, Any],
    claude: Any,  # noqa: F811
) -> None:
    d = _sell_deal(partner, workspace)
    url = f"/t/{d['id']}/assistant"
    fake = claude(
        [
            _propose([{"op": "update_deal", "args": {"stage": "ioi"}}]),
            say("That stage is buyside only."),
        ]
    )
    partner.post(f"{url}/messages", {"text": "Move to IOI"})
    got = _tool_results(fake.requests[1])
    assert got["t2"]["is_error"] and "stage must be one of" in got["t2"]["content"]
    assert not [m for m in partner.get(url).json()["messages"] if m["type"] == "proposal"]


def test_deal_assistant_is_deal_team_only(
    partner: Any,
    make_user: Any,
    workspace: dict[str, Any],
    claude: Any,  # noqa: F811
) -> None:
    fam = workspace["tenant"]["id"]
    d = _sell_deal(partner, workspace)
    family_mgr = make_user("Manager")
    partner.post(f"/t/{fam}/members", {"email": family_mgr.email, "plan_role": "manager"})
    assert family_mgr.get(f"/t/{d['id']}/assistant").status_code == 404
    assert family_mgr.post(f"/t/{d['id']}/assistant/messages", {"text": "hi"}).status_code == 404
    # Not offered on families or companies: their plans have the plan assistant.
    assert partner.get(f"/t/{fam}/assistant").status_code == 404
    # A deal viewer can chat but cannot propose changes.
    viewer = make_user("Manager")
    partner.post(f"/t/{d['id']}/members", {"email": viewer.email, "plan_role": "viewer"})
    fake = claude([_propose([{"op": "take_snapshot", "args": {}}]), say("You cannot edit.")])
    assert viewer.post(f"/t/{d['id']}/assistant/messages", {"text": "Snapshot"}).status_code == 202
    got = _tool_results(fake.requests[1])
    assert got["t2"]["is_error"] and "cannot change this deal" in got["t2"]["content"]
    # Threads are per user.
    assert partner.get(f"/t/{d['id']}/assistant").json()["messages"] == []
