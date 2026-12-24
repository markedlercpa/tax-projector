"""Worker jobs. Each job opens its own tenant-scoped session; RLS applies as in the API."""

import logging
import uuid

from sqlalchemy import select

from app import audit
from app.db import DbScope, scoped_session
from app.models import (
    CalcRun,
    Deliverable,
    ImportBatch,
    Plan,
    QboConnection,
    QboRealmRegistry,
    Tenant,
    WpBinder,
)
from app.services import qbo as qbo_service
from app.tenancy import system_scope

log = logging.getLogger("worker")
JOB_ACTOR = "job:worker"


def pull_books(tenant_id: str, batch_id: str, actor: str) -> None:
    scope = system_scope(tenant_id)
    try:
        with scoped_session(scope) as db:
            batch = db.get(ImportBatch, uuid.UUID(batch_id))
            if batch is None or batch.status != "queued":
                return
            qbo_service.pull_books(db, batch, actor)
    except Exception as e:  # record failure without secrets
        log.warning("pull_books failed for batch %s: %s", batch_id, type(e).__name__)
        with scoped_session(scope) as db:
            batch = db.get(ImportBatch, uuid.UUID(batch_id))
            if batch is not None:
                batch.status = "failed"
                batch.error = str(e)[:500] if not isinstance(e, KeyError) else "Unexpected QBO data"
                audit.record(
                    db,
                    tenant_id=batch.tenant_id,
                    user_oid=actor,
                    action="import.pull_failed",
                    object_type="import_batch",
                    object_id=batch.id,
                    after={"error": batch.error},
                )


def pull_finance(
    tenant_id: str, entity_id: str, through: str, months: int, basis: str, actor: str
) -> None:
    """Monthly trial balances and A/R and A/P aging for the finance section."""
    from datetime import date

    from app.models import Entity
    from app.services import finance as fin

    scope = system_scope(tenant_id)
    try:
        with scoped_session(scope) as db:
            e = db.get(Entity, uuid.UUID(entity_id))
            if e is None:
                return
            fin.pull_qbo(db, e, date.fromisoformat(through), months, basis, actor)
    except Exception as ex:  # record failure without secrets
        log.warning("pull_finance failed for entity %s: %s", entity_id, type(ex).__name__)
        with scoped_session(scope) as db:
            e = db.get(Entity, uuid.UUID(entity_id))
            if e is not None:
                b = fin.settings(db, e, "books")
                msg = str(ex)[:300] if not isinstance(ex, KeyError) else "Unexpected QBO data"
                b["last_pull"] = {"at": fin.now().isoformat(), "status": "failed", "error": msg}
                fin.save_settings(db, e, "books", b, actor)
                audit.record(
                    db,
                    tenant_id=e.tenant_id,
                    user_oid=actor,
                    action="finance.pull_failed",
                    object_type="entity",
                    object_id=e.id,
                    after={"error": msg},
                )


def refresh_connection(tenant_id: str, entity_id: str, actor: str = JOB_ACTOR) -> bool:
    with scoped_session(system_scope(tenant_id)) as db:
        conn = db.scalars(
            select(QboConnection).where(QboConnection.entity_id == uuid.UUID(entity_id))
        ).first()
        if conn is None or conn.status == "disconnected":
            return False
        return qbo_service.refresh_connection(db, conn, actor)


def refresh_all() -> dict[str, int]:
    """Nightly: refresh every active connection and flag any that fail."""
    with scoped_session(DbScope()) as db:
        regs = [(str(r.tenant_id), str(r.entity_id)) for r in db.scalars(select(QboRealmRegistry))]
    ok = failed = 0
    for tid, eid in regs:
        try:
            if refresh_connection(tid, eid):
                ok += 1
            else:
                failed += 1
        except Exception as e:
            failed += 1
            log.warning("refresh failed for a connection: %s", type(e).__name__)
    log.info("nightly refresh: %s ok, %s failed", ok, failed)
    return {"ok": ok, "failed": failed}


def render_pdf(tenant_id: str, deliverable_id: str) -> None:
    from app.pdf import html_to_pdf, render_plan_html

    scope = system_scope(tenant_id)
    try:
        with scoped_session(scope) as db:
            d = db.get(Deliverable, uuid.UUID(deliverable_id))
            if d is None or d.status != "queued":
                return
            run = db.get(CalcRun, d.calc_run_id)
            plan = db.get(Plan, d.plan_id)
            tenant = db.get(Tenant, uuid.UUID(tenant_id))
            assert run is not None and plan is not None and tenant is not None
            html = render_plan_html(tenant.name, plan.tax_year, run)
        pdf = html_to_pdf(html)
        with scoped_session(scope) as db:
            d = db.get(Deliverable, uuid.UUID(deliverable_id))
            assert d is not None
            d.pdf = pdf
            d.status = "ready"
            audit.record(
                db,
                tenant_id=d.tenant_id,
                user_oid=d.created_by,
                action="deliverable.rendered",
                object_type="deliverable",
                object_id=d.id,
                after={"version": d.version, "bytes": len(pdf)},
            )
    except Exception as e:
        log.warning("render_pdf failed: %s", type(e).__name__)
        with scoped_session(scope) as db:
            d = db.get(Deliverable, uuid.UUID(deliverable_id))
            if d is not None:
                d.status = "failed"
                d.error = f"{type(e).__name__}: {str(e)[:300]}"


def render_binder(tenant_id: str, binder_id: str, actor: str) -> None:
    from app.models import TaxReturn
    from app.pdf import html_to_pdf
    from app.services import binder

    scope = system_scope(tenant_id)
    try:
        with scoped_session(scope) as db:
            b = db.get(WpBinder, uuid.UUID(binder_id))
            if b is None or b.status != "queued":
                return
            r = db.get(TaxReturn, b.return_id)
            assert r is not None
            pdf, pages = binder.build(db, r, b.version, html_to_pdf)
            b.pdf = pdf
            b.pages = pages
            b.status = "ready"
            audit.record(
                db,
                tenant_id=b.tenant_id,
                user_oid=actor,
                action="return.binder_rendered",
                object_type="wp_binder",
                object_id=b.id,
                after={"version": b.version, "pages": pages, "bytes": len(pdf)},
            )
    except Exception as e:
        log.warning("render_binder failed: %s", type(e).__name__)
        with scoped_session(scope) as db:
            b = db.get(WpBinder, uuid.UUID(binder_id))
            if b is not None:
                b.status = "failed"
                b.error = f"{type(e).__name__}: {str(e)[:300]}"
