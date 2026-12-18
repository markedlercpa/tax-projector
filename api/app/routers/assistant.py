"""Plan assistant chat: one thread per plan and user, with proposals the user applies."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select

from app.auth import Principal
from app.db import new_session
from app.models import AssistantMessage, AssistantProposal, AssistantThread, Plan, Tenant
from app.permissions import Action
from app.routers.common import get_or_404, parse_id
from app.schemas import Strict
from app.services import assistant
from app.tenancy import NOT_FOUND, TenantContext, principal_scope, tenant_context

router = APIRouter(prefix="/t/{tenant_id}/plans/{plan_id}/assistant")
log = logging.getLogger("assistant")

STALE = timedelta(minutes=10)


class ChatMessage(Strict):
    text: str = Field(min_length=1, max_length=8000)


def _thread(ctx: TenantContext, plan: Plan, create: bool = False) -> AssistantThread | None:
    t = ctx.db.scalars(
        select(AssistantThread).where(
            AssistantThread.plan_id == plan.id, AssistantThread.user_oid == ctx.principal.oid
        )
    ).first()
    if t is None and create:
        t = AssistantThread(tenant_id=ctx.tenant_id, plan_id=plan.id, user_oid=ctx.principal.oid)
        ctx.db.add(t)
        ctx.db.flush()
    return t


def _running(t: AssistantThread) -> bool:
    return t.status == "running" and datetime.now(UTC) - t.updated_at < STALE


def proposal_out(p: AssistantProposal) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "number": p.number,
        "kind": p.kind,
        "summary": p.summary,
        "changes": p.changes,
        "status": p.status,
        "error": p.error,
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
    }


def _messages(ctx: TenantContext, t: AssistantThread) -> list[dict[str, Any]]:
    """The chat as the screen shows it: user text, assistant text and proposals, in order."""
    props = {
        p.number: proposal_out(p)
        for p in ctx.db.scalars(
            select(AssistantProposal).where(AssistantProposal.thread_id == t.id)
        )
    }
    out: list[dict[str, Any]] = []
    for m in ctx.db.scalars(
        select(AssistantMessage)
        .where(AssistantMessage.thread_id == t.id)
        .order_by(AssistantMessage.seq)
    ):
        for b in m.content:
            kind = b.get("type")
            if kind == "text" and b.get("text", "").strip():
                text = b["text"]
                if m.role == "user" and text.startswith("Status updates since"):
                    continue
                out.append({"role": m.role, "type": "text", "text": text})
            elif kind == "tool_result" and not b.get("is_error"):
                content = b.get("content")
                if isinstance(content, str) and content.startswith('{"proposal": '):
                    try:
                        n = int(content[len('{"proposal": ') :].split(",", 1)[0])
                    except ValueError:
                        continue
                    if n in props:
                        out.append({"role": "assistant", "type": "proposal", **props[n]})
    return out


def thread_out(ctx: TenantContext, plan: Plan) -> dict[str, Any]:
    t = _thread(ctx, plan)
    base = {
        "configured": assistant.configured(),
        "can_edit": ctx.can(Action.EDIT_PLAN_DATA),
        "model_note": "AI draft. A team member reviews every number and citation.",
    }
    if t is None:
        return base | {"status": "idle", "activity": "", "error": "", "messages": []}
    return base | {
        "status": "running" if _running(t) else ("error" if t.error else "idle"),
        "activity": t.activity if _running(t) else "",
        "error": t.error,
        "messages": _messages(ctx, t),
    }


@router.get("")
def get_thread(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    return thread_out(ctx, plan)


def _work(
    principal: Principal, tenant_id: uuid.UUID, plan_id: uuid.UUID, thread_id: uuid.UUID
) -> None:
    """Runs after the response: its own session, scoped to the same user and client."""
    s = new_session(principal_scope(principal, str(tenant_id)))
    try:
        tenant = s.get(Tenant, tenant_id)
        plan = s.get(Plan, plan_id)
        t = s.get(AssistantThread, thread_id)
        if tenant is None or plan is None or t is None:
            return
        ctx = TenantContext(db=s, principal=principal, tenant=tenant, plan_role=None, ip="")
        ctx.plan_role = _plan_role(s, principal, tenant_id)
        try:
            assistant.run_turn(ctx, plan, t)
        except Exception as e:  # report any failure in the chat
            s.rollback()
            t = s.get(AssistantThread, thread_id)
            assert t is not None
            t.error = _error_text(e)
            log.warning("assistant turn failed: %s", type(e).__name__)
        t.status = "idle"
        t.activity = ""
        t.updated_at = datetime.now(UTC)
        s.commit()
    finally:
        s.close()


def _plan_role(s: Any, p: Principal, tenant_id: uuid.UUID) -> str | None:
    from sqlalchemy import or_

    from app.models import TenantMember

    m = s.scalars(
        select(TenantMember).where(
            TenantMember.tenant_id == tenant_id,
            or_(TenantMember.user_oid == p.oid, TenantMember.email == p.email),
        )
    ).first()
    return m.plan_role if m else None


def _error_text(e: Exception) -> str:
    import anthropic

    if isinstance(e, anthropic.AuthenticationError):
        return "The Anthropic API key was rejected. Check ANTHROPIC_API_KEY on the API service."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "The Anthropic account does not allow this request."
    if isinstance(e, anthropic.RateLimitError):
        return "The assistant is rate limited. Try again in a minute."
    if isinstance(e, anthropic.APIStatusError) and e.status_code >= 500:
        return "Anthropic had a server error. Try again."
    if isinstance(e, anthropic.APIConnectionError):
        return "Could not reach Anthropic. Try again."
    if isinstance(e, anthropic.APIStatusError):
        return f"The assistant request failed ({e.status_code})."
    return "The assistant hit an error. Try again."


@router.post("/messages", status_code=202)
def send(
    plan_id: str,
    body: ChatMessage,
    background: BackgroundTasks,
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    if not assistant.configured():
        raise HTTPException(503, "The assistant is not set up: add ANTHROPIC_API_KEY to the API")
    t = _thread(ctx, plan, create=True)
    assert t is not None
    if _running(t):
        raise HTTPException(409, "The assistant is still working on your last message")
    content: list[dict[str, Any]] = []
    updates = assistant.status_updates(ctx, t)
    if updates:
        content.append({"type": "text", "text": updates})
    content.append({"type": "text", "text": body.text.strip()})
    assistant._append(ctx, t, "user", content)
    t.status = "running"
    t.activity = "Thinking"
    t.error = ""
    t.updated_at = datetime.now(UTC)
    ctx.db.commit()
    background.add_task(_work, ctx.principal, ctx.tenant_id, plan.id, t.id)
    return thread_out(ctx, plan)


def _proposal(ctx: TenantContext, plan: Plan, proposal_id: str) -> AssistantProposal:
    p = ctx.db.get(AssistantProposal, parse_id(proposal_id))
    t = _thread(ctx, plan)
    if p is None or t is None or p.thread_id != t.id or p.plan_id != plan.id:
        raise NOT_FOUND
    if p.status != "pending":
        raise HTTPException(409, f"Proposal {p.number} is already {p.status}")
    return p


@router.post("/proposals/{proposal_id}/apply")
def apply(
    plan_id: str, proposal_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    p = _proposal(ctx, plan, proposal_id)
    try:
        with ctx.db.begin_nested():
            assistant.apply_proposal(ctx, p)
            ctx.audit(
                "assistant.apply",
                "assistant_proposal",
                p.id,
                after={"number": p.number, "kind": p.kind, "summary": p.summary, "args": p.args},
            )
        p.status = "applied"
    except HTTPException as e:
        if e.status_code == 403:
            raise
        p.status = "failed"
        p.error = str(e.detail)
    p.decided_at = datetime.now(UTC)
    p.decided_by = ctx.principal.oid
    ctx.db.flush()
    return proposal_out(p)


@router.post("/proposals/{proposal_id}/reject")
def reject(
    plan_id: str, proposal_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    plan = get_or_404(ctx, Plan, plan_id)
    p = _proposal(ctx, plan, proposal_id)
    p.status = "rejected"
    p.decided_at = datetime.now(UTC)
    p.decided_by = ctx.principal.oid
    ctx.db.flush()
    return proposal_out(p)


@router.delete("", status_code=204)
def clear(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    """Start a new chat. Proposals still waiting are dropped with it."""
    plan = get_or_404(ctx, Plan, plan_id)
    t = _thread(ctx, plan)
    if t is None:
        return
    if _running(t):
        raise HTTPException(409, "Wait for the assistant to finish first")
    ctx.audit("assistant.clear", "assistant_thread", t.id)
    ctx.db.execute(delete(AssistantThread).where(AssistantThread.id == t.id))
