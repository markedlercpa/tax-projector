"""Plan assistant chat: one thread per plan and user, with proposals the user applies."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import delete, func, select

from app.auth import Principal
from app.db import new_session
from app.models import (
    AssistantFile,
    AssistantMessage,
    AssistantProposal,
    AssistantThread,
    Plan,
    Tenant,
)
from app.permissions import Action
from app.routers.common import get_or_404, parse_id
from app.schemas import Strict
from app.services import assistant
from app.services import assistant_files as files
from app.tenancy import (
    NOT_FOUND,
    TenantContext,
    full_scope,
    principal_scope,
    record_role,
    tenant_context,
)

router = APIRouter(prefix="/t/{tenant_id}/plans/{plan_id}/assistant")
log = logging.getLogger("assistant")

STALE = timedelta(minutes=10)


class ChatMessage(Strict):
    text: str = Field(default="", max_length=8000)
    file_ids: list[str] = Field(default_factory=list, max_length=files.MAX_PER_MESSAGE)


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
        attached = [
            {"id": str(b.get("file_id")), "name": b.get("name", ""), "size": b.get("size", 0)}
            for b in m.content
            if b.get("type") == "ez_file"
        ]
        if attached:
            out.append({"role": "user", "type": "files", "files": attached})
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
        return base | {
            "status": "idle",
            "activity": "",
            "error": "",
            "messages": [],
            "pending_files": [],
        }
    pending = ctx.db.scalars(
        select(AssistantFile)
        .where(AssistantFile.thread_id == t.id, AssistantFile.sent.is_(False))
        .order_by(AssistantFile.created_at)
    )
    return base | {
        "pending_files": [files.file_out(f) for f in pending],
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
    s = new_session(principal_scope(principal))
    try:
        _ok, role = record_role(s, principal, tenant_id)
        base = s.get(Tenant, tenant_id)
        read, write = (
            full_scope(
                s,
                base,
                lambda r, w: principal_scope(
                    principal, str(tenant_id), (tenant_id, *r), (tenant_id, *w)
                ),
            )
            if base is not None
            else ((), ())
        )
        s.commit()
        s.info["scope"] = principal_scope(
            principal, str(tenant_id), (tenant_id, *read), (tenant_id, *write)
        )
        tenant = s.get(Tenant, tenant_id)
        plan = s.get(Plan, plan_id)
        t = s.get(AssistantThread, thread_id)
        if tenant is None or plan is None or t is None:
            return
        ctx = TenantContext(
            db=s,
            principal=principal,
            tenant=tenant,
            plan_role=role,
            ip="",
            read_ids=read,
            write_ids=write,
        )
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
    attach = []
    for fid in dict.fromkeys(body.file_ids):
        f = ctx.db.get(AssistantFile, parse_id(fid))
        if f is None or f.thread_id != t.id:
            raise NOT_FOUND
        if f.sent:
            raise HTTPException(409, f"{f.name} was already sent")
        attach.append(f)
    text = body.text.strip()
    if not text and not attach:
        raise HTTPException(422, "Type a message or attach a file")
    content: list[dict[str, Any]] = []
    updates = assistant.status_updates(ctx, t)
    if updates:
        content.append({"type": "text", "text": updates})
    for f in attach:
        f.sent = True
        content.append({"type": "ez_file", "file_id": str(f.id), "name": f.name, "size": f.size})
    content.append({"type": "text", "text": text or "Please review the attached file."})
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


@router.post("/files", status_code=201)
async def upload_file(
    plan_id: str, request: Request, name: str = "", ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    """Attach a file to the next message. The body is the file itself; name is a query value."""
    plan = get_or_404(ctx, Plan, plan_id)
    if request.headers.get("content-length", "").isdigit() and (
        int(request.headers["content-length"]) > files.MAX_FILE
    ):
        raise HTTPException(413, "Files can be up to 10 MB")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > files.MAX_FILE:
            raise HTTPException(413, "Files can be up to 10 MB")
    if not buf:
        raise HTTPException(422, "The file is empty")
    data = bytes(buf)
    clean = files.clean_name(name)
    kind, media_type, text = files.sniff(clean, data)
    t = _thread(ctx, plan, create=True)
    assert t is not None
    used = ctx.db.scalar(
        select(func.coalesce(func.sum(AssistantFile.size), 0)).where(
            AssistantFile.thread_id == t.id
        )
    )
    if int(used or 0) + len(data) > files.MAX_THREAD:
        raise HTTPException(413, "This chat has 30 MB of files. Start a new chat to attach more.")
    f = AssistantFile(
        tenant_id=ctx.tenant_id,
        thread_id=t.id,
        name=clean,
        media_type=media_type,
        kind=kind,
        size=len(data),
        data=data,
        text_content=text,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(f)
    ctx.db.flush()
    ctx.audit("assistant.file", "assistant_file", f.id, after=files.file_out(f))
    return files.file_out(f)


def _file(ctx: TenantContext, plan: Plan, file_id: str) -> AssistantFile:
    f = ctx.db.get(AssistantFile, parse_id(file_id))
    t = _thread(ctx, plan)
    if f is None or t is None or f.thread_id != t.id:
        raise NOT_FOUND
    return f


@router.get("/files/{file_id}")
def download_file(
    plan_id: str, file_id: str, ctx: TenantContext = Depends(tenant_context)
) -> Response:
    f = _file(ctx, get_or_404(ctx, Plan, plan_id), file_id)
    safe = f.name.replace('"', "'").encode("ascii", "replace").decode()
    return Response(
        content=f.data,
        media_type=f.media_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"'},
    )


@router.delete("/files/{file_id}", status_code=204)
def remove_file(plan_id: str, file_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    """Remove a file that has not been sent yet."""
    f = _file(ctx, get_or_404(ctx, Plan, plan_id), file_id)
    if f.sent:
        raise HTTPException(409, "Sent files stay with the chat; start a new chat to remove them")
    ctx.db.delete(f)
