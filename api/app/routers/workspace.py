"""Workspace, team, entities, taxpayers, ownership, plans, activity."""

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import audit, crypto
from app.models import (
    AuditEvent,
    Entity,
    OutsideOwner,
    Ownership,
    Plan,
    QboConnection,
    Taxpayer,
    Tenant,
    TenantLink,
    TenantMember,
    owner_kind,
)
from app.permissions import Action
from app.routers.common import get_or_404, parse_id
from app.routers.firm import tenant_out
from app.schemas import (
    EntityCreate,
    EntityUpdate,
    MemberCreate,
    MemberUpdate,
    OutsideOwnerCreate,
    OutsideOwnerUpdate,
    OwnershipCreate,
    OwnershipUpdate,
    PlanCreate,
    PlanUpdate,
    PositionsUpdate,
    TaxpayerCreate,
    TaxpayerUpdate,
    TenantUpdate,
)
from app.services import deletion, records, sharepoint
from app.services.periods import plan_periods
from app.tenancy import TenantContext, tenant_context

router = APIRouter(prefix="/t/{tenant_id}")


def member_out(m: TenantMember) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "email": m.email,
        "display_name": m.display_name,
        "plan_role": m.plan_role,
        "linked": m.user_oid is not None,
    }


def entity_out(e: Entity, conn: QboConnection | None = None) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "company_id": str(e.tenant_id),
        "legal_name": e.legal_name,
        "return_form": e.return_form,
        "fye_month": e.fye_month,
        "books_source": e.books_source,
        "ein_on_file": e.ein_enc is not None,
        "qbo_status": conn.status if conn else "not_connected",
        "state": e.state,
        "sstb": e.sstb,
        "ptet_elected": e.ptet_elected,
        "diagram_x": e.diagram_x,
        "diagram_y": e.diagram_y,
    }


def plan_out(p: Plan) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "tax_year": p.tax_year,
        "status": p.status,
        "ytd_period_end": p.ytd_period_end.isoformat(),
        "basis": p.basis,
    }


@router.get("")
def workspace(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return tenant_out(ctx.tenant) | {
        "plan_role": ctx.plan_role,
        "can": {a.value: ctx.can(a) for a in Action},
    }


@router.patch("")
def update_workspace(
    body: TenantUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    before = tenant_out(ctx.tenant)
    if body.name is not None:
        ctx.tenant.name = body.name.strip()
    if body.ignition_link is not None:
        ctx.tenant.ignition_link = body.ignition_link.strip()
    if body.sharepoint_folder is not None:
        folder = sharepoint.clean_folder(body.sharepoint_folder)
        if ".." in folder.split("/"):
            raise HTTPException(422, "Enter the folder path from the library root")
        ctx.tenant.sharepoint_folder = folder
    if body.status is not None:
        ctx.tenant.status = body.status
    ctx.audit("tenant.update", "tenant", ctx.tenant.id, before, tenant_out(ctx.tenant))
    return tenant_out(ctx.tenant)


@router.get("/sharepoint")
def sharepoint_check(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Check that this client's SharePoint folder exists (no files are read)."""
    out: dict[str, Any] = {
        "configured": sharepoint.configured(),
        "folder": ctx.tenant.sharepoint_folder,
        "tax_subfolder": f"{{year}}/Tax/{sharepoint.TAX_SUBFOLDER}",
        "found": None,
        "web_url": "",
        "error": "",
    }
    if out["configured"] and ctx.tenant.sharepoint_folder:
        try:
            r = sharepoint.check_folder(ctx.tenant.sharepoint_folder)
            out["found"], out["web_url"] = True, r["web_url"]
        except sharepoint.SharePointError as e:
            out["found"], out["error"] = False, str(e)
    return out


@router.get("/members")
def members(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    rows = ctx.db.scalars(
        select(TenantMember)
        .where(TenantMember.tenant_id == ctx.tenant_id)
        .order_by(TenantMember.email)
    )
    return [member_out(m) for m in rows]


@router.post("/members", status_code=201)
def add_member(body: MemberCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.MANAGE_TEAM)
    m = TenantMember(
        tenant_id=ctx.tenant_id,
        email=body.email,
        display_name=body.display_name,
        plan_role=body.plan_role,
    )
    ctx.db.add(m)
    try:
        ctx.db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "That email is already on the team") from e
    ctx.audit("member.add", "tenant_member", m.id, after=member_out(m))
    return member_out(m)


@router.patch("/members/{member_id}")
def update_member(
    member_id: str, body: MemberUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.MANAGE_TEAM)
    m = get_or_404(ctx, TenantMember, member_id)
    before = member_out(m)
    if body.display_name is not None:
        m.display_name = body.display_name.strip()
    if body.plan_role is not None:
        m.plan_role = body.plan_role
    ctx.audit("member.update", "tenant_member", m.id, before, member_out(m))
    return member_out(m)


@router.delete("/members/{member_id}", status_code=204)
def remove_member(member_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.MANAGE_TEAM)
    m = get_or_404(ctx, TenantMember, member_id)
    ctx.audit("member.remove", "tenant_member", m.id, before=member_out(m))
    ctx.db.delete(m)


@router.get("/entities")
def entities(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    conns = {c.entity_id: c for c in ctx.db.scalars(select(QboConnection))}
    q = select(Entity).order_by(Entity.legal_name)
    if ctx.kind == "deal":
        # A deal's books are its target's; client companies are read for the charts only.
        targets = select(TenantLink.to_tenant_id).where(
            TenantLink.from_tenant_id == ctx.tenant_id, TenantLink.relation == "target"
        )
        q = q.where(Entity.tenant_id.in_(targets))
    return [entity_out(e, conns.get(e.id)) for e in ctx.db.scalars(q)]


@router.post("/entities", status_code=201)
def add_entity(body: EntityCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    if ctx.kind != "family":
        raise HTTPException(409, "Add companies from the family that owns them")
    # Each company is its own record with its own team, linked to the family that owns it.
    company = records.new_record(ctx, "company", body.legal_name)
    records.link(ctx, ctx.tenant_id, company.id, "owner", inherit=True, pct=Decimal(0))
    e = Entity(
        tenant_id=company.id,
        legal_name=body.legal_name.strip(),
        return_form=body.return_form,
        fye_month=body.fye_month,
        books_source=body.books_source,
        state=body.state,
        sstb=body.sstb,
        ptet_elected=body.ptet_elected,
        diagram_x=body.diagram_x,
        diagram_y=body.diagram_y,
    )
    if body.ein:
        e.ein_enc = crypto.encrypt(str(company.id), "ein", body.ein.replace("-", ""))
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("entity.create", "entity", e.id, after=entity_out(e))
    audit.record(
        ctx.db,
        tenant_id=company.id,
        user_oid=ctx.principal.oid,
        action="tenant.create",
        object_type="tenant",
        object_id=company.id,
        after={"name": company.name, "kind": "company", "family_id": str(ctx.tenant_id)},
        ip=ctx.ip,
    )
    return entity_out(e)


@router.patch("/entities/{entity_id}")
def update_entity(
    entity_id: str, body: EntityUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    e = get_or_404(ctx, Entity, entity_id)
    if not body.model_fields_set:
        raise HTTPException(422, "Nothing to update")
    before = entity_out(e)
    if body.fye_month is not None and body.fye_month != e.fye_month:
        for p in ctx.db.scalars(
            select(Plan).where(Plan.tenant_id.in_((*ctx.write_ids, ctx.tenant_id)))
        ):
            try:
                plan_periods(p.tax_year, body.fye_month, p.ytd_period_end)
            except ValueError as ex:
                raise HTTPException(422, f"{p.tax_year} plan: {ex}") from ex
        e.fye_month = body.fye_month
    if body.legal_name is not None:
        e.legal_name = body.legal_name.strip()
        company = ctx.db.get(Tenant, e.tenant_id)
        if company is not None and company.kind == "company" and ctx.writable(company.id):
            company.name = e.legal_name
    if body.ein is not None:
        e.ein_enc = (
            crypto.encrypt(str(e.tenant_id), "ein", body.ein.replace("-", "")) if body.ein else None
        )
    if body.return_form is not None:
        e.return_form = body.return_form
    if body.books_source is not None:
        e.books_source = body.books_source
    if body.state is not None:
        e.state = body.state
    if body.sstb is not None:
        e.sstb = body.sstb
    if body.ptet_elected is not None:
        e.ptet_elected = body.ptet_elected
    ctx.db.flush()
    ctx.audit("entity.update", "entity", e.id, before=before, after=entity_out(e))
    return entity_out(e)


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    e = get_or_404(ctx, Entity, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    if conn is not None and conn.status != "disconnected":
        raise HTTPException(409, "Disconnect QuickBooks for this entity before deleting it")
    before = entity_out(e, conn)
    company = ctx.db.get(Tenant, e.tenant_id)
    others = [
        lk for lk in records.owner_links(ctx, e.tenant_id) if lk.from_tenant_id != ctx.tenant_id
    ]
    if company is not None and company.kind == "company" and (others or ctx.kind != "family"):
        # Shared with another family (or removed from a company record): this family stops
        # owning it. The company, its books and its other owners are untouched.
        if ctx.kind != "family":
            raise HTTPException(409, "Delete a company from the family that owns it")
        counts = deletion.unlink_entity(ctx.db, e, ctx.tenant_id)
        ctx.audit("entity.unlink", "entity", entity_id, before=before | {"removed": counts})
        return
    counts = deletion.delete_entity(ctx.db, e)
    if company is not None and company.kind == "company":
        for lk in records.owner_links(ctx, company.id):
            ctx.db.delete(lk)
        company.status = "deleted"
    ctx.audit("entity.delete", "entity", entity_id, before=before | {"removed": counts})


@router.get("/entities/{entity_id}")
def entity(entity_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    e = get_or_404(ctx, Entity, entity_id)
    conn = ctx.db.scalars(select(QboConnection).where(QboConnection.entity_id == e.id)).first()
    return entity_out(e, conn)


@router.get("/taxpayers")
def taxpayers(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        taxpayer_out(t) for t in ctx.db.scalars(select(Taxpayer).order_by(Taxpayer.display_name))
    ]


@router.post("/taxpayers", status_code=201)
def add_taxpayer(
    body: TaxpayerCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    t = Taxpayer(
        tenant_id=ctx.tenant_id,
        display_name=body.display_name.strip(),
        type=body.type,
        filing_status=body.filing_status,
        state=body.state,
        diagram_x=body.diagram_x,
        diagram_y=body.diagram_y,
    )
    ctx.db.add(t)
    ctx.db.flush()
    out = taxpayer_out(t)
    ctx.audit("taxpayer.create", "taxpayer", t.id, after=out)
    return out


def taxpayer_out(t: Taxpayer) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "display_name": t.display_name,
        "type": t.type,
        "filing_status": t.filing_status,
        "state": t.state,
        "diagram_x": t.diagram_x,
        "diagram_y": t.diagram_y,
    }


@router.patch("/taxpayers/{taxpayer_id}")
def update_taxpayer(
    taxpayer_id: str, body: TaxpayerUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    t = get_or_404(ctx, Taxpayer, taxpayer_id)
    before = taxpayer_out(t)
    if body.display_name is not None:
        t.display_name = body.display_name.strip()
    if body.type is not None:
        t.type = body.type
    if body.filing_status is not None:
        t.filing_status = body.filing_status
    if body.state is not None:
        t.state = body.state
    ctx.audit("taxpayer.update", "taxpayer", t.id, before, taxpayer_out(t))
    return taxpayer_out(t)


@router.delete("/taxpayers/{taxpayer_id}", status_code=204)
def delete_taxpayer(taxpayer_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    t = get_or_404(ctx, Taxpayer, taxpayer_id)
    before = taxpayer_out(t)
    counts = deletion.delete_taxpayer(ctx.db, t)
    ctx.audit("taxpayer.delete", "taxpayer", taxpayer_id, before=before | {"removed": counts})


def ownership_out(o: Ownership) -> dict[str, Any]:
    return {
        "id": str(o.id),
        "owner_kind": owner_kind(o),
        "owner_id": str(o.owner_taxpayer_id or o.owner_entity_id or o.owner_outside_id),
        "owner_taxpayer_id": str(o.owner_taxpayer_id) if o.owner_taxpayer_id else None,
        "owner_entity_id": str(o.owner_entity_id) if o.owner_entity_id else None,
        "owner_outside_id": str(o.owner_outside_id) if o.owner_outside_id else None,
        "owned_entity_id": str(o.owned_entity_id),
        "profit_pct": str(o.profit_pct),
        "material_participation": o.material_participation,
        "limited_partner": o.limited_partner,
    }


@router.get("/ownership")
def ownership(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [ownership_out(o) for o in ctx.db.scalars(select(Ownership))]


def _owned_total(ctx: TenantContext, entity_id: Any, exclude: Any = None) -> Decimal:
    q = select(func.coalesce(func.sum(Ownership.profit_pct), 0)).where(
        Ownership.owned_entity_id == entity_id
    )
    if exclude is not None:
        q = q.where(Ownership.id != exclude)
    return Decimal(ctx.db.scalar(q) or 0)


def _would_cycle(ctx: TenantContext, owner_entity: Any, owned: Any) -> bool:
    """True when ``owned`` already owns ``owner_entity`` directly or through other entities."""
    edges: dict[Any, set[Any]] = {}
    for o in ctx.db.scalars(select(Ownership).where(Ownership.owner_entity_id.is_not(None))):
        edges.setdefault(o.owned_entity_id, set()).add(o.owner_entity_id)
    # Walk upward from owner_entity through its owners; reaching ``owned`` closes a loop.
    stack, seen = [owner_entity], set()
    while stack:
        n = stack.pop()
        if n == owned:
            return True
        if n in seen:
            continue
        seen.add(n)
        stack.extend(edges.get(n, ()))
    return False


@router.post("/ownership", status_code=201)
def add_ownership(
    body: OwnershipCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    picked = [body.owner_taxpayer_id, body.owner_entity_id, body.owner_outside_id]
    if sum(x is not None for x in picked) != 1:
        raise HTTPException(422, "Choose one owner: a person, an entity or an outside owner")
    e = get_or_404(ctx, Entity, body.owned_entity_id)
    t = get_or_404(ctx, Taxpayer, body.owner_taxpayer_id) if body.owner_taxpayer_id else None
    oe = get_or_404(ctx, Entity, body.owner_entity_id) if body.owner_entity_id else None
    xo = get_or_404(ctx, OutsideOwner, body.owner_outside_id) if body.owner_outside_id else None
    if oe is not None:
        if oe.id == e.id:
            raise HTTPException(422, "An entity cannot own itself")
        if _would_cycle(ctx, oe.id, e.id):
            raise HTTPException(422, f"{e.legal_name} already owns {oe.legal_name}: that is a loop")
    if _owned_total(ctx, e.id) + Decimal(body.profit_pct) > 100:
        raise HTTPException(422, "Ownership of this entity would exceed 100%")
    o = Ownership(
        tenant_id=ctx.tenant_id,
        owner_taxpayer_id=t.id if t else None,
        owner_entity_id=oe.id if oe else None,
        owner_outside_id=xo.id if xo else None,
        owned_entity_id=e.id,
        profit_pct=Decimal(body.profit_pct),
        material_participation=body.material_participation,
        limited_partner=body.limited_partner,
    )
    ctx.db.add(o)
    try:
        ctx.db.flush()
    except IntegrityError as ex:
        raise HTTPException(409, "This owner already has a share of this entity") from ex
    out = ownership_out(o)
    records.refresh_family_pct(ctx, e.tenant_id, e.id)
    ctx.audit("ownership.create", "ownership", o.id, after=out)
    return out


@router.patch("/ownership/{ownership_id}")
def update_ownership(
    ownership_id: str, body: OwnershipUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    o = get_or_404(ctx, Ownership, ownership_id)
    before = ownership_out(o)
    if body.profit_pct is not None:
        if _owned_total(ctx, o.owned_entity_id, o.id) + Decimal(body.profit_pct) > 100:
            raise HTTPException(422, "Ownership of this entity would exceed 100%")
        o.profit_pct = Decimal(body.profit_pct)
    if body.material_participation is not None:
        o.material_participation = body.material_participation
    if body.limited_partner is not None:
        o.limited_partner = body.limited_partner
    ctx.db.flush()
    out = ownership_out(o)
    _refresh_pct(ctx, o.owned_entity_id)
    ctx.audit("ownership.update", "ownership", o.id, before, out)
    return out


@router.delete("/ownership/{ownership_id}", status_code=204)
def remove_ownership(ownership_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    o = get_or_404(ctx, Ownership, ownership_id)
    ctx.audit("ownership.remove", "ownership", o.id, before=ownership_out(o))
    owned = o.owned_entity_id
    ctx.db.delete(o)
    ctx.db.flush()
    _refresh_pct(ctx, owned)


def _refresh_pct(ctx: TenantContext, entity_id: Any) -> None:
    e = ctx.db.get(Entity, entity_id)
    if e is not None:
        records.refresh_family_pct(ctx, e.tenant_id, e.id)


@router.get("/structure")
def structure(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Entities, people and ownership edges for the structure designer, with checks."""
    ents = list(ctx.db.scalars(select(Entity).order_by(Entity.legal_name)))
    tps = list(ctx.db.scalars(select(Taxpayer).order_by(Taxpayer.display_name)))
    outs = list(ctx.db.scalars(select(OutsideOwner).order_by(OutsideOwner.name)))
    edges = list(ctx.db.scalars(select(Ownership)))
    conns = {c.entity_id: c for c in ctx.db.scalars(select(QboConnection))}
    return {
        "entities": [entity_out(e, conns.get(e.id)) for e in ents],
        "taxpayers": [taxpayer_out(t) for t in tps],
        "outside_owners": [outside_out(x) for x in outs],
        "ownership": [ownership_out(o) for o in edges],
        "issues": structure_issues(ents, edges, outs),
    }


def structure_issues(
    ents: list[Entity], edges: list[Ownership], outs: list[OutsideOwner] | None = None
) -> list[dict[str, str]]:
    from ez_engine import PlanEntity, PlanOwnership, StructureError
    from ez_engine import PlanInput as EnginePlan
    from ez_engine.entity import s_corp_outside_owner_issue
    from ez_engine.plan import build_entity_inputs

    out_by_id = {x.id: x for x in outs or []}
    issues: list[dict[str, str]] = []
    by_owned: dict[Any, list[Ownership]] = {}
    for o in edges:
        by_owned.setdefault(o.owned_entity_id, []).append(o)
    for e in ents:
        mine = by_owned.get(e.id, [])
        total = sum((o.profit_pct for o in mine), Decimal(0))
        if not mine:
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "warning",
                    "message": f"{e.legal_name} has no owner.",
                }
            )
        elif total != 100:
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "error",
                    "message": f"{e.legal_name} ownership totals {total}%, not 100%.",
                }
            )
        if e.return_form == "1120-S" and any(o.owner_entity_id for o in mine):
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "warning",
                    "message": f"{e.legal_name}: an entity owner can end the S election "
                    "(Sec. 1361(b)(1)(B)) unless it is disregarded into an individual.",
                }
            )
        if e.return_form == "1120-S":
            for o in mine:
                x = out_by_id.get(o.owner_outside_id) if o.owner_outside_id else None
                note = s_corp_outside_owner_issue(x.owner_type) if x else ""
                if x and note:
                    issues.append(
                        {
                            "entity_id": str(e.id),
                            "level": "warning"
                            if x.owner_type in ("trust", "tax_exempt", "other")
                            else "error",
                            "message": f"{e.legal_name}: {x.name} is an outside "
                            f"{x.owner_type.replace('_', '-')} owner; {note}",
                        }
                    )
        if e.return_form == "1065" and len(mine) == 1:
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "warning",
                    "message": f"{e.legal_name}: one owner. A partnership needs two or "
                    "more; mark it Disregarded or Schedule C.",
                }
            )
        if e.return_form in ("Disregarded", "Schedule C") and (
            len(mine) > 1 or (mine and mine[0].profit_pct != 100)
        ):
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "error",
                    "message": f"{e.legal_name}: {e.return_form} needs one owner at 100%.",
                }
            )
        if e.return_form == "Schedule C" and any(
            o.owner_entity_id or o.owner_outside_id for o in mine
        ):
            issues.append(
                {
                    "entity_id": str(e.id),
                    "level": "error",
                    "message": f"{e.legal_name}: Schedule C must be owned by a person.",
                }
            )
    try:
        build_entity_inputs(
            EnginePlan(
                2026,
                tuple(PlanEntity(str(e.id), e.legal_name, e.return_form) for e in ents),
                (),
                tuple(
                    PlanOwnership(
                        str(o.owner_taxpayer_id or o.owner_entity_id or o.owner_outside_id),
                        owner_kind(o),
                        str(o.owned_entity_id),
                        o.profit_pct,
                    )
                    for o in edges
                ),
            )
        )
    except StructureError as ex:
        issues.append({"entity_id": "", "level": "error", "message": str(ex)})
    return issues


@router.put("/structure/positions", status_code=204)
def save_positions(body: PositionsUpdate, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    kinds: dict[str, Any] = {"entity": Entity, "taxpayer": Taxpayer, "outside": OutsideOwner}
    for n in body.nodes:
        obj: Entity | Taxpayer | OutsideOwner = get_or_404(ctx, kinds[n.kind], n.id)
        obj.diagram_x = n.x
        obj.diagram_y = n.y
    ctx.db.flush()


def outside_out(x: OutsideOwner) -> dict[str, Any]:
    return {
        "id": str(x.id),
        "name": x.name,
        "owner_type": x.owner_type,
        "note": x.note,
        "diagram_x": x.diagram_x,
        "diagram_y": x.diagram_y,
    }


@router.get("/outside-owners")
def outside_owners(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        outside_out(x) for x in ctx.db.scalars(select(OutsideOwner).order_by(OutsideOwner.name))
    ]


@router.post("/outside-owners", status_code=201)
def add_outside_owner(
    body: OutsideOwnerCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    x = OutsideOwner(
        tenant_id=ctx.tenant_id,
        name=body.name.strip(),
        owner_type=body.owner_type,
        note=body.note,
        diagram_x=body.diagram_x,
        diagram_y=body.diagram_y,
    )
    ctx.db.add(x)
    ctx.db.flush()
    ctx.audit("outside_owner.create", "outside_owner", x.id, after=outside_out(x))
    return outside_out(x)


@router.patch("/outside-owners/{owner_id}")
def update_outside_owner(
    owner_id: str, body: OutsideOwnerUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    x = get_or_404(ctx, OutsideOwner, owner_id)
    before = outside_out(x)
    if body.name is not None:
        x.name = body.name.strip()
    if body.owner_type is not None:
        x.owner_type = body.owner_type
    if body.note is not None:
        x.note = body.note
    ctx.db.flush()
    ctx.audit("outside_owner.update", "outside_owner", x.id, before, outside_out(x))
    return outside_out(x)


@router.delete("/outside-owners/{owner_id}", status_code=204)
def delete_outside_owner(owner_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    x = get_or_404(ctx, OutsideOwner, owner_id)
    shares = list(ctx.db.scalars(select(Ownership).where(Ownership.owner_outside_id == x.id)))
    ctx.audit(
        "outside_owner.delete",
        "outside_owner",
        x.id,
        before=outside_out(x) | {"removed_shares": len(shares)},
    )
    for o in shares:
        ctx.db.delete(o)
    ctx.db.flush()
    ctx.db.delete(x)


OTHER_OWNERS = "Other owners"


@router.post("/entities/{entity_id}/other-owners")
def fill_other_owners(
    entity_id: str, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    """Give the rest of an entity (up to 100%) to one shared "Other owners" outside owner."""
    ctx.require(Action.CREATE_WORKSPACE)
    e = get_or_404(ctx, Entity, entity_id)
    x = ctx.db.scalars(select(OutsideOwner).where(OutsideOwner.name == OTHER_OWNERS)).first()
    if x is None:
        x = OutsideOwner(tenant_id=ctx.tenant_id, name=OTHER_OWNERS, owner_type="other")
        ctx.db.add(x)
        ctx.db.flush()
        ctx.audit("outside_owner.create", "outside_owner", x.id, after=outside_out(x))
    o = ctx.db.scalars(
        select(Ownership).where(
            Ownership.owner_outside_id == x.id, Ownership.owned_entity_id == e.id
        )
    ).first()
    rest = 100 - _owned_total(ctx, e.id, o.id if o else None)
    if rest <= 0:
        raise HTTPException(422, f"{e.legal_name} is already owned 100%")
    if o is None:
        o = Ownership(
            tenant_id=ctx.tenant_id,
            owner_outside_id=x.id,
            owned_entity_id=e.id,
            profit_pct=rest,
        )
        ctx.db.add(o)
        ctx.db.flush()
        ctx.audit("ownership.create", "ownership", o.id, after=ownership_out(o))
    else:
        before = ownership_out(o)
        o.profit_pct = rest
        ctx.db.flush()
        ctx.audit("ownership.update", "ownership", o.id, before, ownership_out(o))
    return ownership_out(o)


@router.get("/plans")
def plans(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    return [
        plan_out(p)
        for p in ctx.db.scalars(
            select(Plan).where(Plan.tenant_id == ctx.tenant_id).order_by(Plan.tax_year.desc())
        )
    ]


@router.post("/plans", status_code=201)
def add_plan(body: PlanCreate, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    for e in ctx.db.scalars(select(Entity)):
        try:
            plan_periods(body.tax_year, e.fye_month, body.ytd_period_end)
        except ValueError as ex:
            raise HTTPException(422, f"{e.legal_name}: {ex}") from ex
    p = Plan(
        tenant_id=ctx.tenant_id,
        tax_year=body.tax_year,
        ytd_period_end=body.ytd_period_end,
        basis=body.basis,
    )
    ctx.db.add(p)
    try:
        ctx.db.flush()
    except IntegrityError as ex:
        raise HTTPException(409, "A plan for that tax year already exists") from ex
    ctx.audit("plan.create", "plan", p.id, after=plan_out(p))
    return plan_out(p)


@router.get("/plans/{plan_id}")
def plan(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return plan_out(get_or_404(ctx, Plan, plan_id))


@router.patch("/plans/{plan_id}")
def update_plan(
    plan_id: str, body: PlanUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.CREATE_WORKSPACE)
    p = get_or_404(ctx, Plan, plan_id)
    before = plan_out(p)
    if body.ytd_period_end is not None:
        for e in ctx.db.scalars(select(Entity)):
            try:
                plan_periods(p.tax_year, e.fye_month, body.ytd_period_end)
            except ValueError as ex:
                raise HTTPException(422, f"{e.legal_name}: {ex}") from ex
        p.ytd_period_end = body.ytd_period_end
    if body.basis is not None:
        p.basis = body.basis
    ctx.db.flush()
    ctx.audit("plan.update", "plan", p.id, before, plan_out(p))
    return plan_out(p)


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    ctx.require(Action.CREATE_WORKSPACE)
    p = get_or_404(ctx, Plan, plan_id)
    before = plan_out(p)
    counts = deletion.delete_plan(ctx.db, p)
    ctx.audit("plan.delete", "plan", plan_id, before=before | {"removed": counts})


@router.get("/activity")
def activity(ctx: TenantContext = Depends(tenant_context)) -> list[dict[str, Any]]:
    rows = ctx.db.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id.in_((ctx.tenant_id, *ctx.read_ids)))
        .order_by(AuditEvent.id.desc())
        .limit(200)
    )
    return [
        {
            "at": a.at.isoformat(),
            "user_oid": a.user_oid,
            "action": a.action,
            "object_type": a.object_type,
            "object_id": a.object_id,
        }
        for a in rows
    ]


__all__ = ["parse_id", "router"]
