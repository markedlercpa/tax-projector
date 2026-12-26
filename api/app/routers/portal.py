"""Client portal: what a client sees of their family, companies and deals, and their comments.

A client is a record member with the "client" role. The portal reads only that record, in a
read-only database scope; the one thing a client writes is a comment on a section. Clients see
deliverables only after a Manager or Partner shares them; working numbers, internal notes,
valuations and adjustments never reach the portal.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal, current_principal
from app.db import DbScope, new_session
from app.models import (
    CalcRun,
    Deal,
    DealRequest,
    Deliverable,
    Entity,
    Plan,
    PortalComment,
    Taxpayer,
    TaxReturn,
    Tenant,
    TenantMember,
    WpDocItem,
)
from app.permissions import CLIENT_ROLE, Action
from app.routers.common import get_or_404, parse_id
from app.schemas import Strict
from app.tenancy import NOT_FOUND, TenantContext, tenant_context

router = APIRouter(prefix="/portal")
firm_router = APIRouter(prefix="/t/{tenant_id}")

NO_WRITES = "00000000-0000-0000-0000-000000000000"  # write scope that matches no record


def _mine(p: Principal) -> Any:
    return or_(TenantMember.user_oid == p.oid, TenantMember.email == p.email)


def _scope(p: Principal, tid: str = "", write: bool = False) -> DbScope:
    return DbScope(
        tenant_id=tid,
        user_oid=p.oid,
        user_email=p.email,
        read_tenants=(tid,) if tid else (),
        write_tenants=(tid,) if write else (NO_WRITES,),
    )


@dataclass
class PortalContext:
    db: Session
    principal: Principal
    tenant: Tenant
    ip: str

    def audit(self, action: str, object_type: str, object_id: object, after: Any = None) -> None:
        audit.record(
            self.db,
            tenant_id=self.tenant.id,
            user_oid=self.principal.oid,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            before=None,
            after=after,
            ip=self.ip,
        )

    def writable(self) -> None:
        """Open the record for one write (a comment or an audit line) in a new transaction."""
        self.db.commit()
        self.db.info["scope"] = _scope(self.principal, str(self.tenant.id), write=True)


def _bind(s: Session, p: Principal) -> None:
    for m in s.scalars(select(TenantMember).where(_mine(p), TenantMember.user_oid.is_(None))):
        m.user_oid = p.oid


def portal_context(
    tenant_id: str, request: Request, p: Principal = Depends(current_principal)
) -> Iterator[PortalContext]:
    tid = parse_id(tenant_id)
    s = new_session(_scope(p))
    try:
        member = s.scalars(
            select(TenantMember).where(
                TenantMember.tenant_id == tid, TenantMember.plan_role == CLIENT_ROLE, _mine(p)
            )
        ).first()
        if member is None:
            raise NOT_FOUND
        _bind(s, p)
        s.commit()
        s.info["scope"] = _scope(p, str(tid))
        tenant = s.get(Tenant, tid)
        if tenant is None or tenant.status == "deleted":
            raise NOT_FOUND
        ip = request.client.host if request.client else ""
        yield PortalContext(db=s, principal=p, tenant=tenant, ip=ip)
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# Sections a comment can attach to ---------------------------------------------------------


def sections(db: Session, tenant: Tenant) -> dict[str, str]:
    out = {"general": "General"}
    for pl in db.scalars(select(Plan).where(Plan.tenant_id == tenant.id)):
        out[f"plan:{pl.id}"] = f"{pl.tax_year} tax plan"
    for r, label in _returns(db, tenant):
        out[f"return:{r.id}"] = label
        if r.taxpayer_id is not None:
            for it in db.scalars(select(WpDocItem).where(WpDocItem.return_id == r.id)):
                name = f"{it.name} ({it.payer})" if it.payer else it.name
                out[f"doc:{it.id}"] = f"{r.tax_year} {name}"
    if tenant.kind == "deal":
        out["deal"] = "Deal overview"
        for rq in db.scalars(select(DealRequest).where(DealRequest.tenant_id == tenant.id)):
            out[f"request:{rq.id}"] = f"Request: {rq.request[:80]}"
    return out


def _returns(db: Session, tenant: Tenant) -> list[tuple[TaxReturn, str]]:
    rows = db.scalars(
        select(TaxReturn)
        .where(TaxReturn.tenant_id == tenant.id)
        .order_by(TaxReturn.tax_year.desc())
    ).all()
    out = []
    for r in rows:
        if r.taxpayer_id is not None:
            tp = db.get(Taxpayer, r.taxpayer_id)
            label = f"{r.tax_year} Form 1040" + (f", {tp.display_name}" if tp else "")
        else:
            e = db.get(Entity, r.entity_id) if r.entity_id else None
            label = f"{r.tax_year} Form {r.return_form}" + (f", {e.legal_name}" if e else "")
        out.append((r, label))
    return out


def comment_out(c: PortalComment) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "section": c.section,
        "section_label": c.section_label,
        "body": c.body,
        "author": c.author_name,
        "author_kind": c.author_kind,
        "resolved": c.resolved_at is not None,
        "created_at": c.created_at.isoformat(),
    }


def _comments(db: Session, tid: uuid.UUID) -> list[dict[str, Any]]:
    return [
        comment_out(c)
        for c in db.scalars(
            select(PortalComment)
            .where(PortalComment.tenant_id == tid)
            .order_by(PortalComment.created_at)
        )
    ]


SUMMARY_KEYS = (
    "projected_total_tax",
    "projected_federal_tax",
    "individual_state_tax",
    "entity_state_tax",
)


def _shared(db: Session, plan_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Deliverable)
        .where(
            Deliverable.plan_id == plan_id,
            Deliverable.shared_at.is_not(None),
            Deliverable.status == "ready",
        )
        .order_by(Deliverable.version.desc())
    ).all()
    out = []
    for d in rows:
        run = db.get(CalcRun, d.calc_run_id)
        res = run.results if run else {}
        out.append(
            {
                "id": str(d.id),
                "version": d.version,
                "shared_at": d.shared_at.isoformat() if d.shared_at else None,
                "summary": {k: res.get(k) for k in SUMMARY_KEYS if res.get(k) is not None},
            }
        )
    return out


# Client routes -----------------------------------------------------------------------------


@router.get("/me")
def me(request: Request, p: Principal = Depends(current_principal)) -> dict[str, Any]:
    s = new_session(_scope(p))
    try:
        rows = s.scalars(
            select(TenantMember).where(TenantMember.plan_role == CLIENT_ROLE, _mine(p))
        ).all()
        ids = [m.tenant_id for m in rows]
        _bind(s, p)
        s.commit()
        records = []
        for t in s.scalars(select(Tenant).where(Tenant.id.in_(ids)).order_by(Tenant.name)):
            if t.status != "deleted":
                records.append({"id": str(t.id), "name": t.name, "kind": t.kind})
        return {
            "name": p.name,
            "email": p.email,
            "is_firm": bool(p.roles),
            "records": records,
        }
    finally:
        s.close()


@router.get("/r/{tenant_id}")
def record(ctx: PortalContext = Depends(portal_context)) -> dict[str, Any]:
    db, t = ctx.db, ctx.tenant
    plans = [
        {
            "id": str(pl.id),
            "tax_year": pl.tax_year,
            "status": pl.status,
            "deliverables": _shared(db, pl.id),
        }
        for pl in db.scalars(
            select(Plan).where(Plan.tenant_id == t.id).order_by(Plan.tax_year.desc())
        )
    ]
    returns = []
    for r, label in _returns(db, t):
        docs = []
        if r.taxpayer_id is not None:
            docs = [
                {"id": str(it.id), "name": it.name, "payer": it.payer, "status": it.status}
                for it in db.scalars(
                    select(WpDocItem)
                    .where(WpDocItem.return_id == r.id, WpDocItem.status != "na")
                    .order_by(WpDocItem.position)
                )
            ]
        returns.append(
            {
                "id": str(r.id),
                "label": label,
                "tax_year": r.tax_year,
                "status": r.status,
                "documents": docs,
            }
        )
    deal = None
    if t.kind == "deal":
        d = db.scalars(select(Deal).where(Deal.tenant_id == t.id)).first()
        deal = {
            "stage": d.stage if d else "",
            "status": d.status if d else "",
            "description": d.description if d else "",
            "dates": (d.dates or {}) if d else {},
            "requests": [
                {
                    "id": str(rq.id),
                    "category": rq.category,
                    "request": rq.request,
                    "status": rq.status,
                    "due_date": rq.due_date.isoformat() if rq.due_date else None,
                }
                for rq in db.scalars(
                    select(DealRequest)
                    .where(DealRequest.tenant_id == t.id)
                    .order_by(DealRequest.position)
                )
            ],
        }
    return {
        "id": str(t.id),
        "name": t.name,
        "kind": t.kind,
        "plans": plans,
        "returns": returns,
        "deal": deal,
        "comments": _comments(db, t.id),
    }


@router.get("/r/{tenant_id}/deliverables/{deliverable_id}/pdf")
def deliverable_pdf(deliverable_id: str, ctx: PortalContext = Depends(portal_context)) -> Response:
    d = ctx.db.get(Deliverable, parse_id(deliverable_id))
    if (
        d is None
        or d.tenant_id != ctx.tenant.id
        or d.shared_at is None
        or d.status != "ready"
        or d.pdf is None
    ):
        raise NOT_FOUND
    plan = ctx.db.get(Plan, d.plan_id)
    pdf = d.pdf
    ctx.writable()
    ctx.audit("portal.download", "deliverable", d.id, after={"version": d.version})
    name = f"{ctx.tenant.name} {plan.tax_year if plan else ''} Tax Plan v{d.version}.pdf"
    safe = "".join(ch for ch in name if ch.isalnum() or ch in " .-_")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe}"'},
    )


class CommentIn(Strict):
    section: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=5000)


def _check(db: Session, tenant: Tenant, body: CommentIn) -> tuple[str, str]:
    label = sections(db, tenant).get(body.section)
    if label is None:
        raise HTTPException(422, "Unknown section")
    text = body.body.strip()
    if not text:
        raise HTTPException(422, "Write a comment first")
    return label, text


@router.post("/r/{tenant_id}/comments", status_code=201)
def add_comment(body: CommentIn, ctx: PortalContext = Depends(portal_context)) -> dict[str, Any]:
    label, text = _check(ctx.db, ctx.tenant, body)
    ctx.writable()
    c = PortalComment(
        tenant_id=ctx.tenant.id,
        section=body.section,
        section_label=label,
        body=text,
        author_oid=ctx.principal.oid,
        author_name=ctx.principal.name or ctx.principal.email,
        author_kind="client",
    )
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("portal.comment", "portal_comment", c.id, after={"section": body.section})
    return comment_out(c)


# Firm routes: client access, sharing deliverables, answering comments -----------------------


@firm_router.get("/client-comments")
def firm_comments(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.VIEW)
    return {"sections": sections(ctx.db, ctx.tenant), "comments": _comments(ctx.db, ctx.tenant_id)}


@firm_router.post("/client-comments", status_code=201)
def firm_reply(body: CommentIn, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    label, text = _check(ctx.db, ctx.tenant, body)
    c = PortalComment(
        tenant_id=ctx.tenant_id,
        section=body.section,
        section_label=label,
        body=text,
        author_oid=ctx.principal.oid,
        author_name=ctx.principal.name or ctx.principal.email,
        author_kind="firm",
    )
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("portal.reply", "portal_comment", c.id, after={"section": body.section})
    return comment_out(c)


class ResolveIn(Strict):
    resolved: bool


@firm_router.patch("/client-comments/{comment_id}")
def resolve(
    comment_id: str, body: ResolveIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    c = get_or_404(ctx, PortalComment, comment_id)
    c.resolved_at = datetime.now(UTC) if body.resolved else None
    c.resolved_by = ctx.principal.oid if body.resolved else ""
    ctx.audit("portal.resolve", "portal_comment", c.id, after={"resolved": body.resolved})
    return comment_out(c)


class ShareIn(Strict):
    shared: bool


@firm_router.post("/deliverables/{deliverable_id}/share")
def share(
    deliverable_id: str, body: ShareIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    """Release a reviewed tax plan PDF to the client portal, or take it back."""
    ctx.require(Action.MANAGE_TEAM)  # Manager or Partner: the reviewer releases it
    d = get_or_404(ctx, Deliverable, deliverable_id)
    if body.shared and (d.status != "ready" or d.pdf is None):
        raise HTTPException(409, "The PDF is not ready")
    d.shared_at = datetime.now(UTC) if body.shared else None
    d.shared_by = ctx.principal.oid if body.shared else ""
    ctx.audit(
        "deliverable.share" if body.shared else "deliverable.unshare",
        "deliverable",
        d.id,
        after={"version": d.version},
    )
    return {"id": str(d.id), "shared": d.shared_at is not None}
