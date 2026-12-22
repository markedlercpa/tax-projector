"""Deals: buyside and sellside transactions, visible only to each deal's team.

A deal links to its client side (families and companies, read only) and to its target company.
A buyside target the firm does not already serve is a deal-only company whose books the deal
team keeps; it can be promoted to a regular company after close.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import select

from app import audit
from app.auth import Principal, require
from app.db import DbScope, scoped_session
from app.models import (
    Deal,
    DealAdjustment,
    DealRequest,
    DealSnapshot,
    DealValuation,
    Entity,
    Plan,
    Tenant,
    TenantLink,
    TenantMember,
)
from app.permissions import Action
from app.routers.common import parse_id
from app.routers.records import _can_manage
from app.schemas import Strict
from app.services import deals as svc
from app.services import finance as fin
from app.services import records
from app.tenancy import NOT_FOUND, TenantContext, principal_scope, tenant_context
from ez_engine.finance import qofe

router = APIRouter()

Side = Literal["buy", "sell"]
ReturnForm = Literal["1120-S", "1065", "1120", "Schedule C"]
MONEY = r"^-?\d{1,13}(\.\d{1,2})?$"


class TargetNew(Strict):
    name: str = Field(min_length=1, max_length=200)
    return_form: ReturnForm = "1120-S"
    fye_month: int = Field(default=12, ge=1, le=12)


class DealCreate(Strict):
    name: str = Field(min_length=1, max_length=200)
    side: Side
    family_ids: list[str] = Field(default_factory=list, max_length=20)
    company_ids: list[str] = Field(default_factory=list, max_length=20)
    target_company_id: str | None = None
    new_target: TargetNew | None = None


class DealUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    stage: str | None = None
    status: Literal["active", "closed", "terminated"] | None = None
    description: str | None = Field(default=None, max_length=4000)
    dates: dict[str, str | None] | None = None
    terms: dict[str, str | None] | None = None
    nwc: dict[str, str | None] | None = None
    structure: dict[str, Any] | None = None
    valuation_inputs: dict[str, str | None] | None = None
    dscr_inputs: dict[str, str | None] | None = None
    tax_inputs: dict[str, Any] | None = None


class PartyLink(Strict):
    record_id: str


class RequestIn(Strict):
    category: str = Field(min_length=1, max_length=60)
    request: str = Field(min_length=1, max_length=1000)
    owner: str = Field(default="", max_length=200)
    status: Literal["requested", "received", "reviewed", "na"] = "requested"
    due_date: date | None = None
    notes: str = Field(default="", max_length=4000)


class RequestPatch(Strict):
    category: str | None = Field(default=None, min_length=1, max_length=60)
    request: str | None = Field(default=None, min_length=1, max_length=1000)
    owner: str | None = Field(default=None, max_length=200)
    status: Literal["requested", "received", "reviewed", "na"] | None = None
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)


class AdjustmentIn(Strict):
    period_end: date
    category: str
    label: str = Field(min_length=1, max_length=300)
    amount: str = Field(pattern=MONEY)
    support: str = Field(default="", max_length=2000)


class ValuationIn(Strict):
    as_of: date
    method: Literal["multiple", "loi", "offer", "appraisal", "other"] = "multiple"
    ebitda: str | None = Field(default=None, pattern=MONEY)
    multiple: str | None = Field(default=None, pattern=r"^\d{1,4}(\.\d{1,3})?$")
    enterprise_value: str | None = Field(default=None, pattern=MONEY)
    equity_value: str | None = Field(default=None, pattern=MONEY)
    source: str = Field(default="", max_length=300)
    note: str = Field(default="", max_length=2000)


class SnapshotIn(Strict):
    label: str = Field(default="", max_length=200)


# Helpers --------------------------------------------------------------------------------------


def _deal(ctx: TenantContext) -> Deal:
    if ctx.kind != "deal":
        raise NOT_FOUND
    d = ctx.db.scalars(select(Deal).where(Deal.tenant_id == ctx.tenant_id)).first()
    if d is None:
        raise NOT_FOUND
    return d


def _links(ctx: TenantContext) -> list[TenantLink]:
    return list(
        ctx.db.scalars(select(TenantLink).where(TenantLink.from_tenant_id == ctx.tenant_id))
    )


def _target(ctx: TenantContext) -> tuple[Tenant | None, Entity | None]:
    lk = next((x for x in _links(ctx) if x.relation == "target"), None)
    if lk is None:
        return None, None
    t = ctx.db.get(Tenant, lk.to_tenant_id)
    e = ctx.db.scalars(select(Entity).where(Entity.tenant_id == lk.to_tenant_id)).first()
    return t, e


def _target_entity(ctx: TenantContext) -> Entity:
    _, e = _target(ctx)
    if e is None:
        raise HTTPException(409, "This deal has no target company yet")
    return e


def _touch(d: Deal) -> None:
    d.updated_at = datetime.now(UTC)


def deal_out(ctx: TenantContext, d: Deal) -> dict[str, Any]:
    t = ctx.db.get(Tenant, ctx.tenant_id)
    target, ent = _target(ctx)
    parties = []
    for lk in _links(ctx):
        if lk.relation != "party":
            continue
        p = ctx.db.get(Tenant, lk.to_tenant_id)
        parties.append(
            {
                "id": str(lk.to_tenant_id),
                "name": p.name if p else "",
                "kind": p.kind if p else "",
                "role": lk.role,
            }
        )
    return {
        "id": str(ctx.tenant_id),
        "name": t.name if t else "",
        "side": d.side,
        "stage": d.stage,
        "stages": [{"key": s, "label": svc.STAGE_LABELS[s]} for s in svc.STAGES[d.side]],
        "status": d.status,
        "description": d.description,
        "dates": d.dates or {},
        "terms": d.terms or {},
        "nwc": d.nwc or {},
        "structure": d.structure or {},
        "valuation_inputs": d.valuation_inputs or {},
        "dscr_inputs": d.dscr_inputs or {},
        "tax_inputs": d.tax_inputs or {},
        "parties": sorted(parties, key=lambda p: p["name"]),
        "target": None
        if target is None
        else {
            "company_id": str(target.id),
            "name": target.name,
            "deal_only": target.parent_deal_id == ctx.tenant_id,
            "entity_id": str(ent.id) if ent else None,
            "return_form": ent.return_form if ent else None,
        },
        "updated_at": d.updated_at.isoformat(),
    }


# Create and read -----------------------------------------------------------------------------


@router.post("/deals", status_code=201)
def create_deal(
    body: DealCreate, request: Request, p: Principal = Depends(require(Action.CREATE_WORKSPACE))
) -> dict[str, Any]:
    if body.target_company_id and body.new_target:
        raise HTTPException(422, "Choose an existing target company or a new one, not both")
    if body.side == "sell" and body.new_target:
        raise HTTPException(422, "A sellside target is a company the firm already serves")
    did = uuid.uuid4()
    with scoped_session(principal_scope(p, str(did), (did,), (did,))) as db:
        tenant = Tenant(id=did, name=body.name.strip(), kind="deal", created_by=p.oid)
        db.add(tenant)
        db.flush()
        role = "partner" if "Partner" in p.roles else "manager" if "Manager" in p.roles else None
        ctx = TenantContext(
            db=db,
            principal=p,
            tenant=tenant,
            plan_role=role,
            ip=request.client.host if request.client else "",
            read_ids=(did,),
            write_ids=(did,),
        )
        if role:
            db.add(
                TenantMember(
                    tenant_id=did,
                    user_oid=p.oid,
                    email=p.email,
                    display_name=p.name,
                    plan_role=role,
                )
            )
        db.add(
            Deal(tenant_id=did, side=body.side, stage=svc.STAGES[body.side][0], created_by=p.oid)
        )
        db.flush()
        for rid in [*body.family_ids, *body.company_ids]:
            _add_party(ctx, rid)
        if body.target_company_id:
            cid = parse_id(body.target_company_id)
            company = db.get(Tenant, cid)
            if company is None or company.kind != "company" or not _can_manage(ctx, cid):
                raise NOT_FOUND
            records.extend_scope(ctx, cid)
            records.link(ctx, did, cid, "target", inherit=False, role="")
        elif body.new_target:
            nt = body.new_target
            company = records.new_record(ctx, "company", nt.name, parent_deal_id=did)
            db.add(
                Entity(
                    tenant_id=company.id,
                    legal_name=nt.name.strip(),
                    return_form=nt.return_form,
                    fye_month=nt.fye_month,
                    books_source="manual",
                )
            )
            records.link(ctx, did, company.id, "target", inherit=True)
        d = db.scalars(select(Deal).where(Deal.tenant_id == did)).one()
        out = deal_out(ctx, d)
        audit.record(
            db,
            tenant_id=did,
            user_oid=p.oid,
            action="deal.create",
            object_type="tenant",
            object_id=did,
            after={"name": out["name"], "side": d.side},
            ip=ctx.ip,
        )
        return out


def _add_party(ctx: TenantContext, record_id: str) -> TenantLink:
    rid = parse_id(record_id)
    t = ctx.db.get(Tenant, rid)
    if t is None or t.kind not in ("family", "company") or not _can_manage(ctx, rid):
        raise NOT_FOUND
    # Linking gives the deal team read access to the record; only its managers may do that.
    records.extend_scope(ctx, rid)
    d = ctx.db.scalars(select(Deal).where(Deal.tenant_id == ctx.tenant_id)).one()
    role = "seller" if d.side == "sell" else "buyer"
    return records.link(ctx, ctx.tenant_id, rid, "party", inherit=False, role=role)


@router.get("/t/{tenant_id}/deal")
def get_deal(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return deal_out(ctx, _deal(ctx))


@router.patch("/t/{tenant_id}/deal")
def update_deal(body: DealUpdate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    d = _deal(ctx)
    before = deal_out(ctx, d)
    if body.stage is not None:
        if body.stage not in svc.STAGES[d.side]:
            raise HTTPException(422, f"Unknown stage for a {d.side}side deal")
        d.stage = body.stage
    if body.status is not None:
        d.status = body.status
    if body.name is not None:
        t = ctx.db.get(Tenant, ctx.tenant_id)
        if t is not None:
            t.name = body.name.strip()
    if body.description is not None:
        d.description = body.description
    for key in ("terms", "nwc", "valuation_inputs", "dscr_inputs"):
        v = getattr(body, key)
        if v is not None:
            for k, x in v.items():
                if x not in (None, "") and k not in ("peg_method", "ebitda_basis"):
                    try:
                        Decimal(x)
                    except Exception as e:
                        raise HTTPException(422, f"{k} must be a number") from e
            setattr(d, key, {k: x for k, x in v.items() if x not in (None, "")})
    if body.dates is not None:
        for k, x in body.dates.items():
            if x:
                try:
                    date.fromisoformat(x)
                except ValueError as e:
                    raise HTTPException(422, f"{k} must be a date") from e
        d.dates = {k: x for k, x in body.dates.items() if x}
    if body.structure is not None:
        d.structure = body.structure
    if body.tax_inputs is not None:
        d.tax_inputs = body.tax_inputs
    _touch(d)
    ctx.db.flush()
    out = deal_out(ctx, d)
    ctx.audit("deal.update", "deal", d.id, before, out)
    return out


@router.post("/t/{tenant_id}/deal/parties", status_code=201)
def add_party(body: PartyLink, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    d = _deal(ctx)
    lk = _add_party(ctx, body.record_id)
    ctx.audit("deal.party_add", "tenant", lk.to_tenant_id, after={"role": lk.role})
    return deal_out(ctx, d)


@router.delete("/t/{tenant_id}/deal/parties/{record_id}", status_code=204)
def remove_party(record_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    _deal(ctx)
    rid = parse_id(record_id)
    lk = next((x for x in _links(ctx) if x.relation == "party" and x.to_tenant_id == rid), None)
    if lk is None:
        raise NOT_FOUND
    records.extend_scope(ctx, rid)
    ctx.audit("deal.party_remove", "tenant", rid, before={"role": lk.role})
    ctx.db.delete(lk)


@router.post("/t/{tenant_id}/deal/promote")
def promote_target(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """After a buyside close, the deal-only target becomes a regular company owned by the
    buying families. The deal keeps its link for history."""
    ctx.require(Action.CREATE_WORKSPACE)
    d = _deal(ctx)
    if d.side != "buy" or d.status != "closed":
        raise HTTPException(409, "Promote the target after a buyside deal is marked closed")
    target, _ = _target(ctx)
    if target is None or target.parent_deal_id != ctx.tenant_id:
        raise HTTPException(409, "This deal has no deal-only target to promote")
    families = [
        lk.to_tenant_id
        for lk in _links(ctx)
        if lk.relation == "party"
        and (t := ctx.db.get(Tenant, lk.to_tenant_id))
        and t.kind == "family"
    ]
    if not families:
        raise HTTPException(409, "Add the buying family as a party first")
    for fid in families:
        if not _can_manage(ctx, fid):
            raise HTTPException(403, "You need Manager or Partner on each buying family")
        records.extend_scope(ctx, fid)
        records.link(ctx, fid, target.id, "owner", inherit=True, pct=Decimal(0))
    target.parent_deal_id = None
    ctx.audit(
        "deal.promote_target", "tenant", target.id, after={"families": [str(f) for f in families]}
    )
    return deal_out(ctx, d)


# Diligence requests ---------------------------------------------------------------------------


def request_out(r: DealRequest) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "position": r.position,
        "category": r.category,
        "request": r.request,
        "owner": r.owner,
        "status": r.status,
        "due_date": r.due_date.isoformat() if r.due_date else None,
        "notes": r.notes,
        "updated_by": r.updated_by,
        "updated_at": r.updated_at.isoformat(),
    }


def _request(ctx: TenantContext, rid: str) -> DealRequest:
    r = ctx.db.get(DealRequest, parse_id(rid))
    if r is None or r.tenant_id != ctx.tenant_id:
        raise NOT_FOUND
    return r


@router.get("/t/{tenant_id}/deal/requests")
def list_requests(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    _deal(ctx)
    rows = ctx.db.scalars(
        select(DealRequest)
        .where(DealRequest.tenant_id == ctx.tenant_id)
        .order_by(DealRequest.position, DealRequest.updated_at)
    ).all()
    counts = {
        s: sum(1 for r in rows if r.status == s)
        for s in ("requested", "received", "reviewed", "na")
    }
    return {
        "requests": [request_out(r) for r in rows],
        "counts": counts,
        "categories": svc.REQUEST_CATEGORIES,
    }


@router.post("/t/{tenant_id}/deal/requests", status_code=201)
def add_request(body: RequestIn, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    _deal(ctx)
    n = len(
        ctx.db.scalars(select(DealRequest.id).where(DealRequest.tenant_id == ctx.tenant_id)).all()
    )
    r = DealRequest(
        tenant_id=ctx.tenant_id, position=n, updated_by=ctx.principal.email, **body.model_dump()
    )
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("deal_request.create", "deal_request", r.id, after=request_out(r))
    return request_out(r)


@router.post("/t/{tenant_id}/deal/requests/defaults", status_code=201)
def add_default_requests(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    _deal(ctx)
    have = {
        r.request
        for r in ctx.db.scalars(select(DealRequest).where(DealRequest.tenant_id == ctx.tenant_id))
    }
    n = len(have)
    added = 0
    for cat, text in svc.DEFAULT_REQUESTS:
        if text in have:
            continue
        ctx.db.add(
            DealRequest(
                tenant_id=ctx.tenant_id,
                position=n + added,
                category=cat,
                request=text,
                updated_by=ctx.principal.email,
            )
        )
        added += 1
    ctx.db.flush()
    ctx.audit("deal_request.defaults", "deal", ctx.tenant_id, after={"added": added})
    return list_requests(ctx)


@router.patch("/t/{tenant_id}/deal/requests/{request_id}")
def edit_request(
    request_id: str, body: RequestPatch, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    r = _request(ctx, request_id)
    before = request_out(r)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(r, k, v)
    r.updated_by = ctx.principal.email
    r.updated_at = datetime.now(UTC)
    ctx.db.flush()
    ctx.audit("deal_request.update", "deal_request", r.id, before, request_out(r))
    return request_out(r)


@router.delete("/t/{tenant_id}/deal/requests/{request_id}", status_code=204)
def delete_request(request_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    r = _request(ctx, request_id)
    ctx.audit("deal_request.delete", "deal_request", r.id, before=request_out(r))
    ctx.db.delete(r)


# QofE, NWC and terms ---------------------------------------------------------------------------


def _deal_adjustments(ctx: TenantContext) -> list[DealAdjustment]:
    return list(
        ctx.db.scalars(
            select(DealAdjustment)
            .where(DealAdjustment.tenant_id == ctx.tenant_id)
            .order_by(DealAdjustment.period_end, DealAdjustment.created_at)
        )
    )


def deal_analysis(ctx: TenantContext, d: Deal, as_of: date | None = None) -> dict[str, Any]:
    """The target's rolling QofE with the deal's diligence adjustments and valuation inputs,
    the NWC true-up and the terms from price to cash at close."""
    _, ent = _target(ctx)
    extra = _deal_adjustments(ctx)
    deal_ids = {str(a.id) for a in extra}
    if ent is None:
        q: dict[str, Any] = {"result": None, "valuation": None, "dscr": None, "adjustments": []}
    else:
        q = fin.qofe_view(
            ctx.db,
            ent,
            as_of,
            extra=extra,
            val_in=dict(d.valuation_inputs or {}),
            dscr_in=dict(d.dscr_inputs or {}),
        )
    for a in q.get("adjustments", []):
        a["source"] = "deal" if a["id"] in deal_ids else "company"
    res = q.get("result") or {}
    peg = res.get("nwc_peg")
    nwc = svc.nwc_true_up(d.nwc or {}, Decimal(peg) if peg not in (None, "") else None)
    adj = Decimal(nwc["adjustment"]) if nwc.get("adjustment") else Decimal(0)
    return {
        **q,
        "categories": qofe.CATEGORIES,
        "nwc": nwc,
        "terms": svc.terms_summary(d.terms or {}, adj),
        "note": fin.DRAFT_NOTE,
    }


@router.get("/t/{tenant_id}/deal/qofe")
def get_qofe(
    as_of: date | None = None, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    return deal_analysis(ctx, _deal(ctx), as_of)


def adjustment_out(a: DealAdjustment) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "period_end": a.period_end.isoformat(),
        "category": a.category,
        "label": a.label,
        "amount": str(a.amount),
        "support": a.support,
    }


@router.post("/t/{tenant_id}/deal/adjustments", status_code=201)
def add_adjustment(
    body: AdjustmentIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    _deal(ctx)
    if body.category not in qofe.CATEGORIES:
        raise HTTPException(422, "Unknown adjustment category")
    a = DealAdjustment(
        tenant_id=ctx.tenant_id,
        period_end=body.period_end,
        category=body.category,
        label=body.label.strip(),
        amount=Decimal(body.amount),
        support=body.support,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("deal_adjustment.create", "deal_adjustment", a.id, after=adjustment_out(a))
    return adjustment_out(a)


@router.patch("/t/{tenant_id}/deal/adjustments/{adj_id}")
def edit_adjustment(
    adj_id: str, body: AdjustmentIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = ctx.db.get(DealAdjustment, parse_id(adj_id))
    if a is None or a.tenant_id != ctx.tenant_id:
        raise NOT_FOUND
    if body.category not in qofe.CATEGORIES:
        raise HTTPException(422, "Unknown adjustment category")
    before = adjustment_out(a)
    a.period_end, a.category, a.label = body.period_end, body.category, body.label.strip()
    a.amount, a.support = Decimal(body.amount), body.support
    ctx.db.flush()
    ctx.audit("deal_adjustment.update", "deal_adjustment", a.id, before, adjustment_out(a))
    return adjustment_out(a)


@router.delete("/t/{tenant_id}/deal/adjustments/{adj_id}", status_code=204)
def delete_adjustment(adj_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    a = ctx.db.get(DealAdjustment, parse_id(adj_id))
    if a is None or a.tenant_id != ctx.tenant_id:
        raise NOT_FOUND
    ctx.audit("deal_adjustment.delete", "deal_adjustment", a.id, before=adjustment_out(a))
    ctx.db.delete(a)


# Snapshots ------------------------------------------------------------------------------------


@router.get("/t/{tenant_id}/deal/snapshots")
def list_snapshots(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    _deal(ctx)
    return [
        {
            "id": str(s.id),
            "label": s.label,
            "created_at": s.created_at.isoformat(),
            "created_by": s.created_by,
            "data": s.data,
        }
        for s in ctx.db.scalars(
            select(DealSnapshot)
            .where(DealSnapshot.tenant_id == ctx.tenant_id)
            .order_by(DealSnapshot.created_at.desc())
        )
    ]


@router.post("/t/{tenant_id}/deal/snapshots", status_code=201)
def take_snapshot(body: SnapshotIn, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Freeze the QofE, NWC and terms as they stand (for an LOI, a bring-down or close)."""
    ctx.require(Action.EDIT_PLAN_DATA)
    d = _deal(ctx)
    data = deal_analysis(ctx, d)
    data["stage"] = d.stage
    s = DealSnapshot(
        tenant_id=ctx.tenant_id,
        label=body.label.strip() or f"{svc.STAGE_LABELS[d.stage]} snapshot",
        data=data,
        created_by=ctx.principal.email,
    )
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("deal_snapshot.create", "deal_snapshot", s.id, after={"label": s.label})
    return {"id": str(s.id), "label": s.label, "created_at": s.created_at.isoformat()}


@router.delete("/t/{tenant_id}/deal/snapshots/{snap_id}", status_code=204)
def delete_snapshot(snap_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    s = ctx.db.get(DealSnapshot, parse_id(snap_id))
    if s is None or s.tenant_id != ctx.tenant_id:
        raise NOT_FOUND
    ctx.audit("deal_snapshot.delete", "deal_snapshot", s.id, before={"label": s.label})
    ctx.db.delete(s)


# Valuation marks ------------------------------------------------------------------------------


def valuation_out(v: DealValuation) -> dict[str, Any]:
    return {
        "id": str(v.id),
        "as_of": v.as_of.isoformat(),
        "method": v.method,
        "ebitda": None if v.ebitda is None else str(v.ebitda),
        "multiple": None if v.multiple is None else str(v.multiple),
        "enterprise_value": str(v.enterprise_value),
        "equity_value": None if v.equity_value is None else str(v.equity_value),
        "source": v.source,
        "note": v.note,
    }


@router.get("/t/{tenant_id}/deal/valuations")
def list_valuations(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    _deal(ctx)
    return [
        valuation_out(v)
        for v in ctx.db.scalars(
            select(DealValuation)
            .where(DealValuation.tenant_id == ctx.tenant_id)
            .order_by(DealValuation.as_of)
        )
    ]


@router.post("/t/{tenant_id}/deal/valuations", status_code=201)
def add_valuation(
    body: ValuationIn, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    _deal(ctx)
    ebitda = Decimal(body.ebitda) if body.ebitda else None
    mult = Decimal(body.multiple) if body.multiple else None
    if body.enterprise_value:
        ev = Decimal(body.enterprise_value)
    elif ebitda is not None and mult is not None:
        ev = svc.cents(ebitda * mult)
    else:
        raise HTTPException(422, "Enter an enterprise value, or EBITDA and a multiple")
    v = DealValuation(
        tenant_id=ctx.tenant_id,
        as_of=body.as_of,
        method=body.method,
        ebitda=ebitda,
        multiple=mult,
        enterprise_value=ev,
        equity_value=Decimal(body.equity_value) if body.equity_value else None,
        source=body.source,
        note=body.note,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("deal_valuation.create", "deal_valuation", v.id, after=valuation_out(v))
    return valuation_out(v)


@router.delete("/t/{tenant_id}/deal/valuations/{val_id}", status_code=204)
def delete_valuation(val_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.EDIT_PLAN_DATA)
    v = ctx.db.get(DealValuation, parse_id(val_id))
    if v is None or v.tenant_id != ctx.tenant_id:
        raise NOT_FOUND
    ctx.audit("deal_valuation.delete", "deal_valuation", v.id, before=valuation_out(v))
    ctx.db.delete(v)


# Transaction tax model ------------------------------------------------------------------------


@router.get("/t/{tenant_id}/deal/tax")
def tax_model(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Seller's after-tax proceeds, asset sale against stock sale, from a selling family's plan.

    Runs the multi-year exit engine on the family's plan for the sale year, once as an asset
    sale (or a deemed asset sale under Sec. 338(h)(10) or 336(e)) and once as a stock sale.
    """
    d = _deal(ctx)
    ti = d.tax_inputs or {}
    _, ent = _target(ctx)
    families = [
        lk.to_tenant_id
        for lk in _links(ctx)
        if lk.relation == "party"
        and (t := ctx.db.get(Tenant, lk.to_tenant_id))
        and t.kind == "family"
    ]
    options = []
    for fid in families:
        fam = ctx.db.get(Tenant, fid)
        for pl in ctx.db.scalars(
            select(Plan).where(Plan.tenant_id == fid).order_by(Plan.tax_year.desc())
        ):
            options.append(
                {
                    "plan_id": str(pl.id),
                    "family_id": str(fid),
                    "family": fam.name if fam else "",
                    "tax_year": pl.tax_year,
                }
            )
    out: dict[str, Any] = {"plans": options, "inputs": ti, "results": None, "note": fin.DRAFT_NOTE}
    if d.side != "sell":
        out["message"] = "The seller's tax model applies to sellside deals."
        return out
    if ent is None or not ti.get("plan_id"):
        out["message"] = "Choose the selling family's plan to run the model."
        return out
    pid = parse_id(str(ti["plan_id"]))
    pick = next((o for o in options if o["plan_id"] == str(pid)), None)
    if pick is None:
        raise HTTPException(409, "That plan is not a plan of a selling family on this deal")
    from app.services import multiyear

    fid = uuid.UUID(str(pick["family_id"]))
    owned = [
        lk.to_tenant_id
        for lk in ctx.db.scalars(
            select(TenantLink).where(
                TenantLink.from_tenant_id == fid, TenantLink.relation == "owner"
            )
        )
        if ctx.readable(lk.to_tenant_id)
    ]
    terms = svc.terms_summary(d.terms or {}, Decimal(0))
    price = Decimal(str(ti.get("price") or terms["price"]))
    results = {}
    # Read the family plan exactly as the family sees it: the family and its companies only.
    scope = DbScope(
        tenant_id=str(fid),
        user_oid=ctx.principal.oid,
        user_email=ctx.principal.email,
        read_tenants=tuple(str(x) for x in (fid, *owned)),
        write_tenants=(),
    )
    with scoped_session(scope) as db:
        plan = db.get(Plan, pid)
        if plan is None:
            raise NOT_FOUND
        year = int(ti.get("year") or plan.tax_year)
        for kind in ("asset", "stock"):
            settings = {
                "years": max(1, year - plan.tax_year + 1),
                "growth": [],
                "entity_growth": [],
                "rate_index_pct": "0",
                "exit": {
                    "enabled": True,
                    "year": year,
                    "entity_id": str(ent.id),
                    "kind": kind,
                    "price": str(price),
                    "selling_costs": str(
                        ti.get("selling_costs") or d.terms.get("transaction_costs") or "0"
                    ),
                    "equipment_value": ti.get("equipment_value"),
                    "real_property_value": ti.get("real_property_value"),
                    "other_asset_basis": str(ti.get("other_asset_basis") or "0"),
                    "apply_qsbs": bool(ti.get("apply_qsbs")),
                },
            }
            try:
                res, _ = multiyear.run(db, plan, settings)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            results[kind] = {
                "exit": res["exit"],
                "names": res["names"],
                "rates_verified": res["rates_verified"],
            }
        db.rollback()
    out["results"] = results
    out["price"] = str(price)
    return out


# Structure ------------------------------------------------------------------------------------


@router.get("/t/{tenant_id}/deal/structure/current")
def current_structure(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Today's ownership of the client side, read from the party families' charts, as a
    starting point for the deal's before chart."""
    from app.models import OutsideOwner, Ownership, Taxpayer

    _deal(ctx)
    families = [
        lk.to_tenant_id
        for lk in _links(ctx)
        if lk.relation == "party"
        and (t := ctx.db.get(Tenant, lk.to_tenant_id)) is not None
        and t.kind == "family"
    ]
    names: dict[str, str] = {}
    for tp in ctx.db.scalars(select(Taxpayer).where(Taxpayer.tenant_id.in_(families))):
        names[str(tp.id)] = tp.display_name
    for xo in ctx.db.scalars(select(OutsideOwner).where(OutsideOwner.tenant_id.in_(families))):
        names[str(xo.id)] = xo.name
    for e in ctx.db.scalars(select(Entity)):
        names[str(e.id)] = e.legal_name
    edges = []
    for o in ctx.db.scalars(select(Ownership).where(Ownership.tenant_id.in_(families))):
        owner = o.owner_taxpayer_id or o.owner_entity_id or o.owner_outside_id
        edges.append(
            {
                "owner": names.get(str(owner), ""),
                "owned": names.get(str(o.owned_entity_id), ""),
                "pct": str(o.profit_pct),
            }
        )
    return {"edges": sorted(edges, key=lambda x: (x["owned"], x["owner"]))}


class TargetSet(Strict):
    company_id: str | None = None
    new_target: TargetNew | None = None


@router.put("/t/{tenant_id}/deal/target")
def set_target(body: TargetSet, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Set the target when the deal was opened without one."""
    ctx.require(Action.CREATE_WORKSPACE)
    d = _deal(ctx)
    if (body.company_id is None) == (body.new_target is None):
        raise HTTPException(422, "Choose an existing company or a new one")
    if next((x for x in _links(ctx) if x.relation == "target"), None) is not None:
        raise HTTPException(409, "This deal already has a target")
    if body.company_id:
        cid = parse_id(body.company_id)
        company = ctx.db.get(Tenant, cid)
        if company is None or company.kind != "company" or not _can_manage(ctx, cid):
            raise NOT_FOUND
        records.extend_scope(ctx, cid)
        records.link(ctx, ctx.tenant_id, cid, "target", inherit=False)
    else:
        if d.side == "sell":
            raise HTTPException(422, "A sellside target is a company the firm already serves")
        assert body.new_target is not None
        nt = body.new_target
        company = records.new_record(ctx, "company", nt.name, parent_deal_id=ctx.tenant_id)
        ctx.db.add(
            Entity(
                tenant_id=company.id,
                legal_name=nt.name.strip(),
                return_form=nt.return_form,
                fye_month=nt.fye_month,
                books_source="manual",
            )
        )
        records.link(ctx, ctx.tenant_id, company.id, "target", inherit=True)
    ctx.db.flush()
    out = deal_out(ctx, d)
    ctx.audit("deal.target_set", "deal", d.id, after={"target": out["target"]})
    return out
