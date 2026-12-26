"""Tax compliance returns and their workpapers. Non-members get 404 like every tenant route."""

import io
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import Field, field_validator
from sqlalchemy import func, select

from app.jobs.queue import enqueue
from app.models import (
    Account,
    Entity,
    TaxCategory,
    Taxpayer,
    TaxReturn,
    Tenant,
    WpAje,
    WpBinder,
    WpBookTax,
    WpDocItem,
    WpDocument,
)
from app.permissions import Action
from app.routers.common import get_or_404, parse_id
from app.schemas import Strict
from app.services import assistant_files as files
from app.services import cch, sharepoint
from app.services import compliance as svc
from app.tenancy import NOT_FOUND, TenantContext, tenant_context

router = APIRouter(prefix="/t/{tenant_id}")

MAX_DOC = 25 * 1024 * 1024
MAX_RETURN_DOCS = 300 * 1024 * 1024


def _money(v: str | None) -> str | None:
    if v is None:
        return None
    try:
        return str(svc.amt(v))
    except ValueError as e:
        raise ValueError("not an amount") from e


class ReturnCreate(Strict):
    subject_kind: Literal["entity", "taxpayer"]
    subject_id: str
    tax_year: int = Field(ge=2000, le=2100)
    roll_forward: bool = True


class ReturnUpdate(Strict):
    status: Literal["in_prep", "in_review", "ready", "filed"] | None = None
    preparer: str | None = Field(default=None, max_length=200)
    reviewer: str | None = Field(default=None, max_length=200)
    due_date: date | None = None
    inputs: dict[str, str] | None = None
    apportionment: dict[str, Any] | None = None
    owners: dict[str, dict[str, str]] | None = None
    m2_beginning: str | None = None

    _m = field_validator("m2_beginning")(_money)


class Signoff(Strict):
    section: str = Field(min_length=1, max_length=40)
    action: Literal["prepare", "review", "clear"]


class AccountMap(Strict):
    tax_category_code: str | None = Field(default=None, max_length=60)


class AjeLine(Strict):
    account_id: str
    amount: str  # debit positive, credit negative

    _m = field_validator("amount")(_money)


class AjeCreate(Strict):
    description: str = Field(min_length=1, max_length=500)
    lines: list[AjeLine] = Field(min_length=2, max_length=50)


class BookTaxCreate(Strict):
    description: str = Field(min_length=1, max_length=300)
    kind: Literal["temporary", "permanent"]
    m1_line: str = Field(min_length=1, max_length=10)
    m3_line: str = Field(default="", max_length=10)
    amount: str
    beginning_cumulative: str = "0"
    book_amount: str | None = None
    authority: str = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=1000)

    _m = field_validator("amount", "beginning_cumulative", "book_amount")(_money)


class BookTaxUpdate(Strict):
    description: str | None = Field(default=None, min_length=1, max_length=300)
    kind: Literal["temporary", "permanent"] | None = None
    m1_line: str | None = Field(default=None, min_length=1, max_length=10)
    m3_line: str | None = Field(default=None, max_length=10)
    amount: str | None = None
    beginning_cumulative: str | None = None
    book_amount: str | None = None
    clear_book_amount: bool = False
    authority: str | None = Field(default=None, min_length=1, max_length=500)
    note: str | None = Field(default=None, max_length=1000)

    _m = field_validator("amount", "beginning_cumulative", "book_amount")(_money)


class ItemCreate(Strict):
    item_key: str = Field(default="custom", max_length=40)
    name: str = Field(default="", max_length=200)
    category: str = Field(default="", max_length=80)
    payer: str = Field(default="", max_length=200)


class ItemUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    payer: str | None = Field(default=None, max_length=200)
    status: Literal["requested", "received", "reviewed", "na"] | None = None
    data: dict[str, str] | None = None
    note: str | None = Field(default=None, max_length=2000)
    position: int | None = Field(default=None, ge=0, le=100000)


class DocumentUpdate(Strict):
    item_id: str | None = None


# Helpers -------------------------------------------------------------------------------------


def _ret(ctx: TenantContext, return_id: str) -> TaxReturn:
    """A business return lives on the company; the family that owns the company can open it too
    (it reads and writes its companies). An individual return lives on the family."""
    r = ctx.db.get(TaxReturn, parse_id(return_id))
    if r is None or not ctx.readable(r.tenant_id):
        raise NOT_FOUND
    return r


def _editable(ctx: TenantContext, r: TaxReturn) -> None:
    if not ctx.writable(r.tenant_id):
        raise NOT_FOUND
    ctx.require(Action.EDIT_PLAN_DATA)
    if r.status == "filed":
        raise HTTPException(409, "This return is marked filed. Reopen it to make changes.")


def _touch(r: TaxReturn) -> None:
    r.updated_at = svc.now()


def _business(r: TaxReturn) -> None:
    if r.kind != "business":
        raise HTTPException(409, "This applies to business returns only")


def _individual(r: TaxReturn) -> None:
    if r.kind != "individual":
        raise HTTPException(409, "This applies to individual returns only")


# Returns -------------------------------------------------------------------------------------


@router.get("/returns")
def list_returns(ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    scope = [ctx.tenant_id, *ctx.read_ids]
    rows = ctx.db.scalars(
        select(TaxReturn)
        .where(TaxReturn.tenant_id.in_(scope))
        .order_by(TaxReturn.tax_year.desc(), TaxReturn.created_at)
    ).all()
    entities = ctx.db.scalars(
        select(Entity)
        .where(Entity.tenant_id.in_(scope), Entity.return_form.in_(svc.BUSINESS_FORMS))
        .order_by(Entity.legal_name)
    ).all()
    taxpayers = ctx.db.scalars(
        select(Taxpayer).where(Taxpayer.tenant_id == ctx.tenant_id).order_by(Taxpayer.display_name)
    ).all()
    return {
        "returns": [svc.return_out(ctx.db, r) for r in rows],
        "subjects": [
            {"kind": "entity", "id": str(e.id), "name": e.legal_name, "form": e.return_form}
            for e in entities
        ]
        + [
            {"kind": "taxpayer", "id": str(t.id), "name": t.display_name, "form": "1040"}
            for t in taxpayers
        ],
    }


@router.post("/returns", status_code=201)
def create_return(
    body: ReturnCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    ctx.require(Action.EDIT_PLAN_DATA)
    sid = parse_id(body.subject_id)
    if body.subject_kind == "entity":
        e = ctx.db.get(Entity, sid)
        if e is None or not ctx.writable(e.tenant_id):
            raise NOT_FOUND
        if e.return_form not in svc.BUSINESS_FORMS:
            raise HTTPException(422, f"{e.return_form} entities file with their owner's return")
        dup = TaxReturn.entity_id == e.id
        pe = svc.period_end_for(e.fye_month, body.tax_year)
        r = TaxReturn(
            tenant_id=e.tenant_id,
            tax_year=body.tax_year,
            kind="business",
            entity_id=e.id,
            return_form=e.return_form,
            period_end=pe,
        )
    else:
        t = ctx.db.get(Taxpayer, sid)
        if t is None or t.tenant_id != ctx.tenant_id:
            raise NOT_FOUND
        dup = TaxReturn.taxpayer_id == t.id
        r = TaxReturn(
            tenant_id=ctx.tenant_id,
            tax_year=body.tax_year,
            kind="individual",
            taxpayer_id=t.id,
            return_form="1040",
            period_end=date(body.tax_year, 12, 31),
        )
    if ctx.db.scalars(select(TaxReturn).where(dup, TaxReturn.tax_year == body.tax_year)).first():
        raise HTTPException(409, f"A {body.tax_year} return already exists for this client")
    r.due_date = svc.default_due(r.return_form, r.period_end)[0]
    r.preparer = ctx.principal.name or ctx.principal.email
    r.created_by = ctx.principal.oid
    r.settings = {}
    r.signoffs = {}
    ctx.db.add(r)
    ctx.db.flush()
    notes: list[str] = []
    prior = svc.prior_return(ctx.db, r) if body.roll_forward else None
    if prior is not None:
        notes = svc.roll_forward(ctx.db, r, prior, ctx.principal.oid)
    elif r.kind == "individual":
        tp = ctx.db.get(Taxpayer, r.taxpayer_id)
        assert tp is not None
        svc.seed_items(ctx.db, r, tp, ctx.principal.oid)
        notes.append("Started from the standard document list.")
    ctx.db.flush()
    ctx.audit("return.create", "tax_return", r.id, after=svc.return_out(ctx.db, r))
    return svc.return_out(ctx.db, r) | {"notes": notes}


@router.get("/returns/{return_id}")
def get_return(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    return svc.workpaper(ctx.db, _ret(ctx, return_id))


@router.patch("/returns/{return_id}")
def update_return(
    return_id: str, body: ReturnUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    ctx.require(Action.EDIT_PLAN_DATA)
    before = svc.return_out(ctx.db, r)
    reopening = body.status is not None and body.status != "filed" and r.status == "filed"
    if r.status == "filed" and not reopening:
        raise HTTPException(409, "This return is marked filed. Reopen it to make changes.")
    if body.status in ("ready", "filed") or reopening:
        ctx.require(Action.CLOSE_BOOKS)
    if body.status == "ready":
        sections = svc.SECTIONS_BUSINESS if r.kind == "business" else svc.SECTIONS_INDIVIDUAL
        missing = [
            lbl for k, lbl in sections if not (r.signoffs or {}).get(k, {}).get("reviewed_by")
        ]
        if missing:
            raise HTTPException(409, "Review every section first: " + ", ".join(missing))
    if body.status is not None:
        r.status = body.status
    if body.preparer is not None:
        r.preparer = body.preparer.strip()
    if body.reviewer is not None:
        r.reviewer = body.reviewer.strip()
    if body.due_date is not None:
        r.due_date = body.due_date
    s = dict(r.settings or {})
    if body.inputs is not None:
        clean = {}
        for k, v in body.inputs.items():
            if v.strip():
                try:
                    clean[k[:60]] = str(svc.amt(v))
                except ValueError as e:
                    raise HTTPException(422, f"{k}: {e}") from e
        s["inputs"] = clean
    if body.apportionment is not None:
        s["apportionment"] = _clean_apportionment(body.apportionment)
    if body.owners is not None:
        owners: dict[str, dict[str, str]] = {}
        for oid, vals in body.owners.items():
            row = {}
            for k, v in vals.items():
                if str(v).strip():
                    try:
                        row[k[:60]] = str(svc.amt(v))
                    except ValueError as e:
                        raise HTTPException(422, f"{k}: {e}") from e
            owners[oid[:60]] = row
        s["owners"] = owners
    if body.m2_beginning is not None:
        s["m2"] = {"beginning": body.m2_beginning}
    r.settings = s
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.update", "tax_return", r.id, before, svc.return_out(ctx.db, r))
    return svc.return_out(ctx.db, r)


def _clean_apportionment(raw: dict[str, Any]) -> dict[str, Any]:
    keys = ("sales", "payroll", "property_begin", "property_end")

    def amounts(d: Any) -> dict[str, str]:
        out = {}
        for k in keys:
            v = (d or {}).get(k)
            if v not in (None, ""):
                try:
                    out[k] = str(svc.amt(v))
                except ValueError as e:
                    raise HTTPException(422, f"{k}: {e}") from e
        return out

    states = []
    seen = set()
    for s in raw.get("states") or []:
        st = str((s or {}).get("state", "")).strip().upper()[:2]
        if not st or st in seen:
            continue
        seen.add(st)
        states.append({"state": st, **amounts(s)})
    return {"everywhere": amounts(raw.get("everywhere")), "states": states[:60]}


@router.delete("/returns/{return_id}", status_code=204)
def delete_return(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    ctx.audit("return.delete", "tax_return", r.id, before=svc.return_out(ctx.db, r))
    ctx.db.delete(r)


@router.post("/returns/{return_id}/signoff")
def signoff(
    return_id: str, body: Signoff, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    sections = dict(svc.SECTIONS_BUSINESS if r.kind == "business" else svc.SECTIONS_INDIVIDUAL)
    if body.section not in sections:
        raise HTTPException(422, "Unknown section")
    so = dict(r.signoffs or {})
    cur = dict(so.get(body.section) or {})
    who = ctx.principal.name or ctx.principal.email or ctx.principal.oid
    if body.action == "prepare":
        cur.update(
            {
                "prepared_by": who,
                "prepared_oid": ctx.principal.oid,
                "prepared_at": svc.now().isoformat(),
            }
        )
        cur.pop("reviewed_by", None)
        cur.pop("reviewed_at", None)
    elif body.action == "review":
        ctx.require(Action.CLOSE_BOOKS)
        if not cur.get("prepared_by"):
            raise HTTPException(409, "Sign off as preparer first")
        if cur.get("prepared_oid") == ctx.principal.oid:
            raise HTTPException(409, "The reviewer must be someone other than the preparer")
        cur.update({"reviewed_by": who, "reviewed_at": svc.now().isoformat()})
    else:
        cur = {}
    so[body.section] = cur
    r.signoffs = so
    if r.status == "ready" and body.action != "review":
        r.status = "in_review"
    _touch(r)
    ctx.db.flush()
    ctx.audit(
        "return.signoff", "tax_return", r.id, after={"section": body.section, "action": body.action}
    )
    return svc.return_out(ctx.db, r)


# Business: mapping, adjusting entries, book-to-tax rows --------------------------------------


@router.patch("/returns/{return_id}/accounts/{account_id}")
def map_account(
    return_id: str, account_id: str, body: AccountMap, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _business(r)
    _editable(ctx, r)
    a = get_or_404(ctx, Account, account_id)
    if a.entity_id != r.entity_id:
        raise NOT_FOUND
    if body.tax_category_code and ctx.db.get(TaxCategory, body.tax_category_code) is None:
        raise HTTPException(422, "Unknown tax category")
    before = {"tax_category_code": a.tax_category_code}
    a.tax_category_code = body.tax_category_code or None
    _touch(r)
    ctx.db.flush()
    ctx.audit("account.map", "account", a.id, before, {"tax_category_code": a.tax_category_code})
    return {"account_id": str(a.id), "tax_category_code": a.tax_category_code}


@router.post("/returns/{return_id}/ajes", status_code=201)
def add_aje(
    return_id: str, body: AjeCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _business(r)
    _editable(ctx, r)
    total = Decimal(0)
    lines = []
    for ln in body.lines:
        a = ctx.db.get(Account, parse_id(ln.account_id))
        if a is None or a.entity_id != r.entity_id:
            raise HTTPException(422, "Every line must use an account of this entity")
        amt = svc.amt(ln.amount)
        if amt == 0:
            continue
        total += amt
        lines.append({"account_id": str(a.id), "account": a.name, "amount": str(amt)})
    if len(lines) < 2:
        raise HTTPException(422, "An entry needs at least two lines with amounts")
    if total != 0:
        raise HTTPException(422, f"Debits and credits differ by {total}")
    n = (ctx.db.scalar(select(func.max(WpAje.number)).where(WpAje.return_id == r.id)) or 0) + 1
    j = WpAje(
        tenant_id=r.tenant_id,
        return_id=r.id,
        number=n,
        description=body.description,
        lines=lines,
        created_by=ctx.principal.name or ctx.principal.oid,
    )
    ctx.db.add(j)
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.aje_create", "wp_aje", j.id, after=svc.aje_out(j))
    return svc.aje_out(j)


@router.delete("/returns/{return_id}/ajes/{aje_id}", status_code=204)
def delete_aje(return_id: str, aje_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    j = ctx.db.get(WpAje, parse_id(aje_id))
    if j is None or j.return_id != r.id:
        raise NOT_FOUND
    ctx.audit("return.aje_delete", "wp_aje", j.id, before=svc.aje_out(j))
    ctx.db.delete(j)
    _touch(r)


def _check_lines(r: TaxReturn, m1: str | None, m3: str | None) -> None:
    if m1 is not None and m1 not in {x["line"] for x in svc.lines_for(r.return_form, "M1")}:
        raise HTTPException(422, f"{m1} is not a {r.return_form} Schedule M-1 line")
    if m3 and m3 not in {x["line"] for x in svc.lines_for(r.return_form, "M3")}:
        raise HTTPException(422, f"{m3} is not a {r.return_form} Schedule M-3 line")


@router.post("/returns/{return_id}/book-tax", status_code=201)
def add_book_tax(
    return_id: str, body: BookTaxCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _business(r)
    _editable(ctx, r)
    _check_lines(r, body.m1_line, body.m3_line)
    pos = (
        ctx.db.scalar(select(func.max(WpBookTax.position)).where(WpBookTax.return_id == r.id)) or 0
    ) + 10
    m = WpBookTax(
        tenant_id=r.tenant_id,
        return_id=r.id,
        position=pos,
        description=body.description,
        kind=body.kind,
        m1_line=body.m1_line,
        m3_line=body.m3_line,
        amount=svc.amt(body.amount),
        beginning_cumulative=svc.amt(body.beginning_cumulative),
        book_amount=None if body.book_amount is None else svc.amt(body.book_amount),
        authority=body.authority,
        note=body.note,
        created_by=ctx.principal.oid,
    )
    ctx.db.add(m)
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.book_tax_create", "wp_book_tax", m.id, after=svc.book_tax_out(m))
    return svc.book_tax_out(m)


@router.patch("/returns/{return_id}/book-tax/{row_id}")
def update_book_tax(
    return_id: str, row_id: str, body: BookTaxUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    m = ctx.db.get(WpBookTax, parse_id(row_id))
    if m is None or m.return_id != r.id:
        raise NOT_FOUND
    _check_lines(r, body.m1_line, body.m3_line)
    before = svc.book_tax_out(m)
    for f in ("description", "kind", "m1_line", "m3_line", "authority", "note"):
        v = getattr(body, f)
        if v is not None:
            setattr(m, f, v)
    if body.amount is not None:
        m.amount = svc.amt(body.amount)
    if body.beginning_cumulative is not None:
        m.beginning_cumulative = svc.amt(body.beginning_cumulative)
    if body.clear_book_amount:
        m.book_amount = None
    elif body.book_amount is not None:
        m.book_amount = svc.amt(body.book_amount)
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.book_tax_update", "wp_book_tax", m.id, before, svc.book_tax_out(m))
    return svc.book_tax_out(m)


@router.delete("/returns/{return_id}/book-tax/{row_id}", status_code=204)
def delete_book_tax(
    return_id: str, row_id: str, ctx: TenantContext = Depends(tenant_context)
) -> None:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    m = ctx.db.get(WpBookTax, parse_id(row_id))
    if m is None or m.return_id != r.id:
        raise NOT_FOUND
    ctx.audit("return.book_tax_delete", "wp_book_tax", m.id, before=svc.book_tax_out(m))
    ctx.db.delete(m)
    _touch(r)


# Individual: document items and uploads ------------------------------------------------------


def _item(ctx: TenantContext, r: TaxReturn, item_id: str) -> WpDocItem:
    it = ctx.db.get(WpDocItem, parse_id(item_id))
    if it is None or it.return_id != r.id:
        raise NOT_FOUND
    return it


@router.post("/returns/{return_id}/items", status_code=201)
def add_item(
    return_id: str, body: ItemCreate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _individual(r)
    _editable(ctx, r)
    t = svc.template(body.item_key)
    name = body.name.strip() or (t["name"] if t else "")
    if not name:
        raise HTTPException(422, "Name the item")
    pos = (
        ctx.db.scalar(select(func.max(WpDocItem.position)).where(WpDocItem.return_id == r.id)) or 0
    ) + 10
    it = WpDocItem(
        tenant_id=r.tenant_id,
        return_id=r.id,
        position=pos,
        item_key=body.item_key if t else "custom",
        category=body.category.strip() or (t["category"] if t else "Other"),
        name=name,
        payer=body.payer.strip(),
        updated_by=ctx.principal.name or ctx.principal.oid,
    )
    ctx.db.add(it)
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.item_create", "wp_doc_item", it.id, after={"name": it.name})
    return svc.item_out(it, [])


@router.patch("/returns/{return_id}/items/{item_id}")
def update_item(
    return_id: str, item_id: str, body: ItemUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    it = _item(ctx, r, item_id)
    before = {"status": it.status, "data": it.data, "name": it.name, "payer": it.payer}
    for f in ("name", "category", "payer", "status", "note", "position"):
        v = getattr(body, f)
        if v is not None:
            setattr(it, f, v.strip() if isinstance(v, str) else v)
    if body.data is not None:
        kinds = {
            f["key"]: f["kind"] for f in (svc.template(it.item_key) or {"fields": []})["fields"]
        }
        allowed = set(kinds)
        if it.item_key == "k1":
            allowed.add("form")
        clean: dict[str, str] = {}
        for k, v in body.data.items():
            if k not in allowed:
                raise HTTPException(422, f"{k} is not a field of this item")
            if not str(v).strip():
                continue
            if k == "form":
                if v not in svc.BUSINESS_FORMS:
                    raise HTTPException(422, "form must be 1120-S, 1065 or 1120")
                clean[k] = v
                continue
            if kinds.get(k) == "text":
                text = " ".join(str(v).split())
                if len(text) > 100:
                    raise HTTPException(422, f"{k}: 100 characters at most")
                clean[k] = text
                continue
            try:
                clean[k] = str(svc.amt(v))
            except ValueError as e:
                raise HTTPException(422, f"{k}: {e}") from e
        it.data = clean
    it.updated_by = ctx.principal.name or ctx.principal.oid
    it.updated_at = svc.now()
    _touch(r)
    ctx.db.flush()
    ctx.audit(
        "return.item_update",
        "wp_doc_item",
        it.id,
        before,
        {"status": it.status, "data": it.data, "name": it.name, "payer": it.payer},
    )
    docs = svc.documents(ctx.db, r)
    return svc.item_out(it, docs)


@router.delete("/returns/{return_id}/items/{item_id}", status_code=204)
def delete_item(return_id: str, item_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    it = _item(ctx, r, item_id)
    ctx.audit("return.item_delete", "wp_doc_item", it.id, before={"name": it.name})
    ctx.db.delete(it)
    _touch(r)


@router.post("/returns/{return_id}/documents", status_code=201)
async def upload_document(
    return_id: str,
    request: Request,
    name: str = Query(min_length=1, max_length=300),
    item_id: str | None = Query(default=None),
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    it = _item(ctx, r, item_id) if item_id else None
    if request.headers.get("content-length", "").isdigit() and (
        int(request.headers["content-length"]) > MAX_DOC
    ):
        raise HTTPException(413, "Documents can be up to 25 MB")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > MAX_DOC:
            raise HTTPException(413, "Documents can be up to 25 MB")
    if not buf:
        raise HTTPException(422, "The file is empty")
    data = bytes(buf)
    clean = files.clean_name(name)
    _kind, media_type, _text = files.sniff(clean, data)
    used = ctx.db.scalar(
        select(func.coalesce(func.sum(WpDocument.size), 0)).where(WpDocument.return_id == r.id)
    )
    if int(used or 0) + len(data) > MAX_RETURN_DOCS:
        raise HTTPException(413, "This return has 300 MB of documents")
    d = WpDocument(
        tenant_id=r.tenant_id,
        return_id=r.id,
        item_id=it.id if it else None,
        name=clean,
        media_type=media_type,
        size=len(data),
        data=data,
        uploaded_by=ctx.principal.name or ctx.principal.oid,
    )
    ctx.db.add(d)
    if it is not None and it.status == "requested":
        it.status = "received"
        it.updated_at = svc.now()
    queue = sp_ready(ctx, r)
    if queue:
        d.sp_status = "queued"
    _touch(r)
    ctx.db.flush()
    ctx.audit(
        "return.document_upload",
        "wp_document",
        d.id,
        after={"name": d.name, "size": d.size, "item_id": item_id},
    )
    out = svc.document_out(d)
    if queue:
        ctx.db.commit()
        _sync(r, "document", d.id, ctx.principal.oid)
    return out


def sp_ready(ctx: TenantContext, r: TaxReturn) -> bool:
    t = ctx.db.get(Tenant, r.tenant_id)
    return sharepoint.configured() and t is not None and bool(t.sharepoint_folder)


def _sync(r: TaxReturn, kind: str, obj_id: uuid.UUID, actor: str) -> None:
    enqueue(
        "sync_sharepoint", tenant_id=str(r.tenant_id), kind=kind, obj_id=str(obj_id), actor=actor
    )


@router.post("/returns/{return_id}/sharepoint-sync", status_code=202)
def sharepoint_sync(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    """Queue every document and ready binder not yet copied (or that failed)."""
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    if not sharepoint.configured():
        raise HTTPException(409, "SharePoint is not set up for Gameplan yet")
    if not sp_ready(ctx, r):
        raise HTTPException(409, "Set this client's SharePoint folder first")
    todo: list[tuple[str, uuid.UUID]] = []
    for d in ctx.db.scalars(
        select(WpDocument).where(
            WpDocument.return_id == r.id, WpDocument.sp_status.in_(["", "failed"])
        )
    ):
        d.sp_status = "queued"
        todo.append(("document", d.id))
    for b in ctx.db.scalars(
        select(WpBinder).where(
            WpBinder.return_id == r.id,
            WpBinder.status == "ready",
            WpBinder.sp_status.in_(["", "failed"]),
        )
    ):
        b.sp_status = "queued"
        todo.append(("binder", b.id))
    ctx.audit("return.sharepoint_queue", "tax_return", r.id, after={"count": len(todo)})
    ctx.db.commit()
    for kind, oid in todo:
        _sync(r, kind, oid, ctx.principal.oid)
    return {"queued": len(todo)}


def _doc(ctx: TenantContext, r: TaxReturn, doc_id: str) -> WpDocument:
    d = ctx.db.get(WpDocument, parse_id(doc_id))
    if d is None or d.return_id != r.id:
        raise NOT_FOUND
    return d


@router.get("/returns/{return_id}/documents/{doc_id}")
def download_document(
    return_id: str, doc_id: str, ctx: TenantContext = Depends(tenant_context)
) -> Response:
    r = _ret(ctx, return_id)
    d = _doc(ctx, r, doc_id)
    safe = d.name.replace('"', "")
    return Response(
        d.data,
        media_type=d.media_type,
        headers={"Content-Disposition": f'inline; filename="{safe}"'},
    )


@router.patch("/returns/{return_id}/documents/{doc_id}")
def move_document(
    return_id: str, doc_id: str, body: DocumentUpdate, ctx: TenantContext = Depends(tenant_context)
) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    d = _doc(ctx, r, doc_id)
    d.item_id = _item(ctx, r, body.item_id).id if body.item_id else None
    _touch(r)
    ctx.db.flush()
    ctx.audit("return.document_move", "wp_document", d.id, after={"item_id": body.item_id})
    return svc.document_out(d)


@router.delete("/returns/{return_id}/documents/{doc_id}", status_code=204)
def delete_document(
    return_id: str, doc_id: str, ctx: TenantContext = Depends(tenant_context)
) -> None:
    r = _ret(ctx, return_id)
    _editable(ctx, r)
    d = _doc(ctx, r, doc_id)
    ctx.audit("return.document_delete", "wp_document", d.id, before={"name": d.name})
    ctx.db.delete(d)
    _touch(r)


# Binder and export ---------------------------------------------------------------------------


def binder_out(b: WpBinder) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "version": b.version,
        "status": b.status,
        "pages": b.pages,
        "error": b.error,
        "created_by": b.created_by,
        "created_at": b.created_at.isoformat(),
    } | svc.sp_out(b)


@router.get("/returns/{return_id}/binders")
def list_binders(
    return_id: str, ctx: TenantContext = Depends(tenant_context)
) -> list[dict[str, Any]]:
    r = _ret(ctx, return_id)
    return [
        binder_out(b)
        for b in ctx.db.scalars(
            select(WpBinder).where(WpBinder.return_id == r.id).order_by(WpBinder.version.desc())
        )
    ]


@router.post("/returns/{return_id}/binders", status_code=202)
def build_binder(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _individual(r)
    ctx.require(Action.EDIT_PLAN_DATA)
    v = (
        ctx.db.scalar(select(func.max(WpBinder.version)).where(WpBinder.return_id == r.id)) or 0
    ) + 1
    b = WpBinder(
        tenant_id=r.tenant_id,
        return_id=r.id,
        version=v,
        created_by=ctx.principal.name or ctx.principal.oid,
    )
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("return.binder_queue", "wp_binder", b.id, after={"version": v})
    out = binder_out(b)
    ctx.db.commit()
    enqueue(
        "render_binder", tenant_id=str(r.tenant_id), binder_id=str(b.id), actor=ctx.principal.oid
    )
    return out


@router.get("/returns/{return_id}/binders/{binder_id}/pdf")
def download_binder(
    return_id: str, binder_id: str, ctx: TenantContext = Depends(tenant_context)
) -> Response:
    r = _ret(ctx, return_id)
    b = ctx.db.get(WpBinder, parse_id(binder_id))
    if b is None or b.return_id != r.id:
        raise NOT_FOUND
    if b.status != "ready" or b.pdf is None:
        raise HTTPException(409, f"Binder v{b.version} is {b.status}")
    fname = f"{svc.subject_name(ctx.db, r)} {r.tax_year} Prep Binder.pdf".replace('"', "")
    return Response(
        b.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/returns/{return_id}/export")
def export_workpapers(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> Response:
    from app.services.compliance_export import workbook

    r = _ret(ctx, return_id)
    wp = svc.workpaper(ctx.db, r)
    buf = io.BytesIO()
    workbook(wp).save(buf)
    kind = "Tax Workpapers" if r.kind == "business" else "Pre-Calculation and Input Listing"
    fname = f"{svc.subject_name(ctx.db, r)} {r.tax_year} {kind}.xlsx".replace('"', "")
    ctx.audit("return.export", "tax_return", r.id, after={"file": fname})
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


_ = uuid  # keep the import for parse_id users


# CCH import file -------------------------------------------------------------------------------


@router.put("/returns/{return_id}/prior-year-dat")
async def upload_prior_dat(
    return_id: str,
    request: Request,
    name: str = Query(min_length=1, max_length=300),
    ctx: TenantContext = Depends(tenant_context),
) -> dict[str, Any]:
    """Store last year's CCH export (recall file) for the header and the year-over-year check."""
    r = _ret(ctx, return_id)
    _individual(r)
    _editable(ctx, r)
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > cch.MAX_RECALL:
            raise HTTPException(413, "CCH exports can be up to 10 MB")
    try:
        text = cch.decode(bytes(buf))
    except cch.DatError as e:
        raise HTTPException(422, str(e)) from e
    info = cch.header_info(text)
    if info["return_type"] != "I":
        raise HTTPException(422, "This CCH export is not an individual (1040) return")
    r.prior_dat = bytes(buf)
    r.prior_dat_name = files.clean_name(name)
    r.prior_dat_at = svc.now()
    _touch(r)
    # The header holds the SSN: the audit trail keeps only the year and client ID.
    ctx.audit(
        "return.cch_prior_upload",
        "tax_return",
        r.id,
        after={"name": r.prior_dat_name, "year": info["year"], "client_id": info["client_id"]},
    )
    return cch.report(ctx.db, r)


@router.delete("/returns/{return_id}/prior-year-dat", status_code=204)
def delete_prior_dat(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> None:
    r = _ret(ctx, return_id)
    _individual(r)
    _editable(ctx, r)
    r.prior_dat, r.prior_dat_name, r.prior_dat_at = None, "", None
    _touch(r)
    ctx.audit("return.cch_prior_delete", "tax_return", r.id)


@router.get("/returns/{return_id}/cch")
def cch_report(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> dict[str, Any]:
    r = _ret(ctx, return_id)
    _individual(r)
    return cch.report(ctx.db, r)


@router.get("/returns/{return_id}/cch.dat")
def cch_file(return_id: str, ctx: TenantContext = Depends(tenant_context)) -> Response:
    r = _ret(ctx, return_id)
    _individual(r)
    try:
        header = cch.header_for(r)
    except cch.DatError as e:
        raise HTTPException(409, str(e)) from e
    built = cch.build(ctx.db, r)
    if not built.forms:
        raise HTTPException(409, "No keyed amount has a CCH field yet, so the file would be empty")
    data = cch.render(header, built.forms)
    ctx.audit(
        "return.cch_export",
        "tax_return",
        r.id,
        after={"forms": [f for f, _n, _i in built.forms], "lines": len(built.lines)},
    )
    ctx.db.commit()
    fname = f"{svc.subject_name(ctx.db, r)} {r.tax_year} CCH Import.dat".replace('"', "")
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
