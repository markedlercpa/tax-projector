"""Deletes that remove a record and everything that depends on it, inside the caller's
tenant-scoped transaction (RLS applies to every statement). The audit log keeps a record of
what was removed; audit rows themselves are append-only and are never deleted."""

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AssistantThread,
    BookTaxItem,
    CalcRun,
    Deliverable,
    Entity,
    ImportBatch,
    ManualAdjustment,
    Ownership,
    Plan,
    PlanInput,
    ProjectionLine,
    QboConnection,
    Taxpayer,
    TbLine,
)


def _count(db: Session, stmt: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


def delete_plan(db: Session, plan: Plan) -> dict[str, int]:
    batches = select(ImportBatch.id).where(ImportBatch.plan_id == plan.id)
    counts = {
        "batches": _count(db, batches),
        "calculations": _count(db, select(CalcRun.id).where(CalcRun.plan_id == plan.id)),
        "deliverables": _count(db, select(Deliverable.id).where(Deliverable.plan_id == plan.id)),
    }
    db.execute(delete(Deliverable).where(Deliverable.plan_id == plan.id))
    db.execute(delete(CalcRun).where(CalcRun.plan_id == plan.id))
    db.execute(delete(TbLine).where(TbLine.batch_id.in_(batches)))
    db.execute(delete(ImportBatch).where(ImportBatch.plan_id == plan.id))
    db.execute(delete(ProjectionLine).where(ProjectionLine.plan_id == plan.id))
    db.execute(delete(ManualAdjustment).where(ManualAdjustment.plan_id == plan.id))
    db.execute(delete(BookTaxItem).where(BookTaxItem.plan_id == plan.id))
    db.execute(delete(PlanInput).where(PlanInput.plan_id == plan.id))
    # Messages and proposals go with the thread (ON DELETE CASCADE).
    db.execute(delete(AssistantThread).where(AssistantThread.plan_id == plan.id))
    db.delete(plan)
    db.flush()
    return counts


def delete_batch(db: Session, batch: ImportBatch) -> int:
    n = _count(db, select(TbLine.id).where(TbLine.batch_id == batch.id))
    db.execute(delete(TbLine).where(TbLine.batch_id == batch.id))
    db.delete(batch)
    db.flush()
    return n


def delete_entity(db: Session, entity: Entity) -> dict[str, int]:
    eid = entity.id
    counts = {
        "batches": _count(db, select(ImportBatch.id).where(ImportBatch.entity_id == eid)),
        "accounts": _count(db, select(Account.id).where(Account.entity_id == eid)),
        "ownership": _count(
            db,
            select(Ownership.id).where(
                (Ownership.owned_entity_id == eid) | (Ownership.owner_entity_id == eid)
            ),
        ),
    }
    db.execute(delete(TbLine).where(TbLine.entity_id == eid))
    db.execute(delete(ImportBatch).where(ImportBatch.entity_id == eid))
    db.execute(delete(ProjectionLine).where(ProjectionLine.entity_id == eid))
    db.execute(delete(ManualAdjustment).where(ManualAdjustment.entity_id == eid))
    db.execute(delete(BookTaxItem).where(BookTaxItem.entity_id == eid))
    db.execute(delete(Account).where(Account.entity_id == eid))
    db.execute(delete(Ownership).where(Ownership.owned_entity_id == eid))
    db.execute(delete(Ownership).where(Ownership.owner_entity_id == eid))
    db.execute(delete(PlanInput).where(PlanInput.entity_id == eid))
    db.execute(delete(QboConnection).where(QboConnection.entity_id == eid))
    db.delete(entity)
    db.flush()
    return counts


def delete_taxpayer(db: Session, taxpayer: Taxpayer) -> dict[str, int]:
    tid = taxpayer.id
    counts = {
        "ownership": _count(db, select(Ownership.id).where(Ownership.owner_taxpayer_id == tid)),
        "adjustments": _count(
            db, select(ManualAdjustment.id).where(ManualAdjustment.taxpayer_id == tid)
        ),
    }
    db.execute(delete(ManualAdjustment).where(ManualAdjustment.taxpayer_id == tid))
    db.execute(delete(Ownership).where(Ownership.owner_taxpayer_id == tid))
    db.execute(delete(PlanInput).where(PlanInput.taxpayer_id == tid))
    db.delete(taxpayer)
    db.flush()
    return counts


def unlink_entity(db: Session, entity: Entity, family_id: Any) -> dict[str, int]:
    """A family stops owning a shared company: remove the family's own rows for it (its people's
    shares, its plans' books and inputs for the company) and the family's link. The company and
    its data stay for its other owners."""
    from app.models import TenantLink

    eid = entity.id
    own = (Ownership.tenant_id == family_id) & (
        (Ownership.owned_entity_id == eid) | (Ownership.owner_entity_id == eid)
    )
    counts = {"ownership": _count(db, select(Ownership.id).where(own))}
    plans = select(Plan.id).where(Plan.tenant_id == family_id)
    db.execute(delete(TbLine).where(TbLine.entity_id == eid, TbLine.tenant_id == family_id))
    db.execute(
        delete(ImportBatch).where(ImportBatch.entity_id == eid, ImportBatch.plan_id.in_(plans))
    )
    for model in (ProjectionLine, ManualAdjustment, BookTaxItem, PlanInput):
        db.execute(delete(model).where(model.entity_id == eid, model.plan_id.in_(plans)))
    db.execute(delete(Ownership).where(own))
    db.execute(
        delete(TenantLink).where(
            TenantLink.from_tenant_id == family_id,
            TenantLink.to_tenant_id == entity.tenant_id,
            TenantLink.relation == "owner",
        )
    )
    db.flush()
    return counts
