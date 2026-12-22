"""Plan step status: what is done, what needs attention and what blocks the next step.

The UI's step rail reads this. Steps follow SPEC.md "Plan workflow" for Slice 1:
Setup, Books, Mapping, Projections, Tax results, Deliverable. A step is locked until the
one before it is complete.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CalcRun,
    Deliverable,
    Entity,
    ImportBatch,
    ManualAdjustment,
    Ownership,
    Plan,
    QboConnection,
    Taxpayer,
)
from app.services import calc
from app.services.periods import plan_periods
from app.services.projections import adopted_batch, source_plan
from app.services.qbo import balance_checks, unmapped_accounts

STEPS = ("setup", "books", "mapping", "projections", "results", "deliverable")
LABELS = {
    "setup": "Setup",
    "books": "Books",
    "mapping": "Mapping",
    "projections": "Projections",
    "results": "Tax results",
    "deliverable": "Deliverable",
}


@dataclass
class Step:
    key: str
    state: str = "not_started"  # not_started, in_progress, attention, complete, locked
    summary: str = ""
    blockers: list[str] = field(default_factory=list)

    def out(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": LABELS[self.key],
            "state": self.state,
            "summary": self.summary,
            "blockers": self.blockers,
        }


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def plan_status(db: Session, plan: Plan) -> dict[str, Any]:
    entities = db.scalars(select(Entity).order_by(Entity.legal_name)).all()
    taxpayers = db.scalars(select(Taxpayer)).all()
    owners = db.scalars(select(Ownership)).all()
    conns = {c.entity_id: c for c in db.scalars(select(QboConnection))}
    batches = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.plan_id == plan.id)
        .order_by(ImportBatch.created_at.desc())
    ).all()

    ent_rows: list[dict[str, Any]] = []
    setup = Step("setup")
    books = Step("books")
    mapping = Step("mapping")

    if not entities:
        setup.blockers.append("Add at least one entity.")
    if not taxpayers:
        setup.blockers.append("Add at least one owner (taxpayer).")

    for e in entities:
        pct = sum((o.profit_pct for o in owners if o.owned_entity_id == e.id), Decimal("0"))
        conn = conns.get(e.id)
        qbo = conn.status if conn else "not_connected"
        try:
            per = plan_periods(plan.tax_year, e.fye_month, plan.ytd_period_end)
            periods: dict[str, str] | None = {
                "py_fye": per.py_end.isoformat(),
                "py_ytd": per.py_ytd_end.isoformat(),
                "cy_ytd": per.cy_ytd_end.isoformat(),
            }
        except ValueError:
            periods = None
        src = source_plan(db, plan, e)
        if src.id != plan.id:
            # Books come from the company's own plan (the K-1 pull); nothing to load here.
            sp = plan_periods(src.tax_year, e.fye_month, src.ytd_period_end)
            cb = adopted_batch(db, src.id, e.id, sp)
            ent_rows.append(
                {
                    "id": str(e.id),
                    "periods": periods,
                    "name": e.legal_name,
                    "return_form": e.return_form,
                    "books_source": e.books_source,
                    "ownership_pct": f"{pct.normalize():f}",
                    "qbo_status": qbo,
                    "latest_batch": None,
                    "committed_batch_id": str(cb.id) if cb else None,
                    "outdated_batches": 0,
                    "company_plan": {
                        "tenant_id": str(src.tenant_id),
                        "plan_id": str(src.id),
                        "ytd_period_end": src.ytd_period_end.isoformat(),
                    },
                }
            )
            if pct != 100:
                shown = f"{pct.normalize():f}"
                setup.blockers.append(f"{e.legal_name}: ownership totals {shown}%, not 100%.")
            continue
        mine = [b for b in batches if b.entity_id == e.id]
        if periods is not None:
            in_period = [
                b for b in mine if b.as_of_py_fye == per.py_end and b.as_of_cy_ytd == per.cy_ytd_end
            ]
            outdated = len(mine) - len(in_period)
            mine = in_period
        else:
            outdated = 0
        latest = mine[0] if mine else None
        committed = next((b for b in mine if b.status == "committed"), None)
        checks = balance_checks(db, latest) if latest and latest.status != "queued" else []
        balanced = bool(checks) and all(bool(c["balanced"]) for c in checks)
        unmapped = (
            len(unmapped_accounts(db, latest))
            if latest and latest.status in ("pulled", "committed")
            else 0
        )
        if pct != 100:
            shown = f"{pct.normalize():f}"
            setup.blockers.append(f"{e.legal_name}: ownership totals {shown}%, not 100%.")
        if e.books_source == "qbo" and qbo != "connected" and committed is None:
            setup.blockers.append(f"{e.legal_name}: connect QuickBooks.")
        ent_rows.append(
            {
                "id": str(e.id),
                "periods": periods,
                "name": e.legal_name,
                "return_form": e.return_form,
                "books_source": e.books_source,
                "ownership_pct": f"{pct.normalize():f}",
                "qbo_status": qbo,
                "latest_batch": (
                    {
                        "id": str(latest.id),
                        "status": latest.status,
                        "source": latest.source,
                        "error": latest.error,
                        "created_at": latest.created_at.isoformat(),
                        "checks": checks,
                        "balanced": balanced,
                        "unmapped": unmapped,
                    }
                    if latest
                    else None
                ),
                "committed_batch_id": str(committed.id) if committed else None,
                "outdated_batches": outdated,
                "company_plan": None,
            }
        )

    # Setup
    if setup.blockers:
        setup.state = "attention" if entities or taxpayers else "not_started"
        setup.summary = _plural(len(setup.blockers), "item") + " to finish"
    else:
        setup.state = "complete"
        setup.summary = f"{_plural(len(entities), 'entity')}, {_plural(len(taxpayers), 'owner')}"

    # Books: every entity has a balanced pull (or a committed batch).
    pending = [r for r in ent_rows if r["latest_batch"] and r["latest_batch"]["status"] == "queued"]
    for r in ent_rows:
        lb = r["latest_batch"]
        if r["committed_batch_id"] and (lb is None or lb["status"] == "committed"):
            continue
        if lb is None and r["outdated_batches"]:
            books.blockers.append(
                f"{r['name']}: books on file are for an earlier date. Load them again."
            )
        elif lb is None:
            how = {
                "qbo": "pull books from QuickBooks",
                "import": "import the trial balance",
                "manual": "enter the trial balance",
            }.get(r["books_source"], "add books")
            books.blockers.append(f"{r['name']}: {how}.")
        elif lb["status"] == "queued":
            books.blockers.append(f"{r['name']}: pull in progress.")
        elif lb["status"] == "failed":
            books.blockers.append(f"{r['name']}: last pull failed. {lb['error']}".strip())
        elif not lb["balanced"]:
            books.blockers.append(f"{r['name']}: trial balance does not balance.")
    if not entities:
        books.state = "not_started"
    elif not books.blockers:
        books.state = "complete"
        books.summary = "Balanced"
    elif pending:
        books.state = "in_progress"
        books.summary = "Pulling"
    elif any(r["latest_batch"] for r in ent_rows):
        books.state = "attention"
        books.summary = _plural(len(books.blockers), "issue")
    else:
        books.summary = "No books yet"

    # Mapping: every entity's books are committed (commit requires every account mapped).
    total_unmapped = 0
    for r in ent_rows:
        lb = r["latest_batch"]
        if lb and lb["status"] == "pulled":
            total_unmapped += lb["unmapped"]
            if lb["unmapped"]:
                mapping.blockers.append(
                    f"{r['name']}: {_plural(lb['unmapped'], 'account')} unmapped."
                )
            else:
                mapping.blockers.append(f"{r['name']}: all mapped. Commit the books.")
        elif not r["committed_batch_id"]:
            mapping.blockers.append(f"{r['name']}: no books to map yet.")
    if entities and not mapping.blockers:
        mapping.state = "complete"
        mapping.summary = "Committed"
    elif total_unmapped:
        mapping.state = "attention"
        mapping.summary = f"{total_unmapped} unmapped"
    elif any(r["latest_batch"] for r in ent_rows):
        mapping.state = "in_progress"
        mapping.summary = "Ready to commit"

    # Results: latest calculation matches current inputs.
    results = Step("results")
    projections = Step("projections")
    latest_run = db.scalars(
        select(CalcRun).where(CalcRun.plan_id == plan.id).order_by(CalcRun.created_at.desc())
    ).first()
    current_hash = calc.snapshot_hash(calc.build_snapshot(db, plan)) if entities else ""
    stale = latest_run is not None and latest_run.snapshot_hash != current_hash
    if latest_run is None:
        results.summary = "Not run"
        results.blockers.append("Run the calculation.")
    elif stale:
        results.state = "attention"
        results.summary = "Inputs changed"
        results.blockers.append("Inputs changed since the last run. Run the calculation again.")
    else:
        results.state = "complete"
        tax = latest_run.results.get("projected_federal_tax")
        results.summary = "Complete"
        if tax is not None:
            results.summary = f"Federal tax ${Decimal(str(tax)):,.0f}"

    # Projections are available, and never block, once the books are committed.
    if mapping.state == "complete":
        n = len(
            db.scalars(
                select(ManualAdjustment).where(
                    ManualAdjustment.plan_id == plan.id,
                    ManualAdjustment.target_kind == "projection",
                )
            ).all()
        )
        projections.state = "complete"
        projections.summary = _plural(n, "override") if n else "Ready"

    # Deliverable: a ready PDF from the latest calculation.
    deliverable = Step("deliverable")
    latest_pdf = db.scalars(
        select(Deliverable)
        .where(Deliverable.plan_id == plan.id)
        .order_by(Deliverable.version.desc())
    ).first()
    if latest_pdf is None:
        deliverable.summary = "Not generated"
        deliverable.blockers.append("Generate the Draft PDF.")
    elif latest_pdf.status == "queued":
        deliverable.state = "in_progress"
        deliverable.summary = f"v{latest_pdf.version} generating"
    elif latest_pdf.status == "failed":
        deliverable.state = "attention"
        deliverable.summary = f"v{latest_pdf.version} failed"
        deliverable.blockers.append(latest_pdf.error or "PDF generation failed.")
    elif stale or (latest_run is not None and latest_pdf.calc_run_id != latest_run.id):
        deliverable.state = "attention"
        deliverable.summary = f"v{latest_pdf.version} is out of date"
        deliverable.blockers.append("The PDF is from an older calculation. Generate it again.")
    else:
        deliverable.state = "complete"
        deliverable.summary = f"Draft v{latest_pdf.version} ready"

    steps = [setup, books, mapping, projections, results, deliverable]
    # Gate: a step opens only when the one before it is complete.
    open_ = True
    for s in steps:
        if not open_:
            s.state = "locked"
        elif s.state != "complete":
            open_ = False
    current = next((s.key for s in steps if s.state != "complete"), "deliverable")
    return {
        "plan_id": str(plan.id),
        "current_step": current,
        "steps": [s.out() for s in steps],
        "entities": ent_rows,
        "calculation_current": latest_run is not None and not stale,
    }
