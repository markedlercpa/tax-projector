"""ORM models. Schema is defined by the Alembic migrations; these map onto it."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ARRAY, BigInteger, ForeignKey, LargeBinary, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Money = Numeric(18, 2)


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _tenant_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"), index=True)


class AppUser(Base):
    __tablename__ = "app_user"
    oid: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, default="")
    display_name: Mapped[str] = mapped_column(Text, default="")
    roles: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    last_seen_at: Mapped[datetime] = mapped_column(default=_now)


class TaxCategory(Base):
    __tablename__ = "tax_category"
    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    pl_section: Mapped[str] = mapped_column(Text)
    m1_rule: Mapped[str] = mapped_column(Text, default="none")
    sort_order: Mapped[int] = mapped_column(default=0)


class TaxRate(Base):
    __tablename__ = "tax_rate_table"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tax_year: Mapped[int]
    jurisdiction: Mapped[str] = mapped_column(Text)
    rate_key: Mapped[str] = mapped_column(Text)
    filing_status: Mapped[str] = mapped_column(Text, default="")
    seq: Mapped[int] = mapped_column(default=1)
    threshold: Mapped[Decimal | None] = mapped_column(Money)
    rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    amount: Mapped[Decimal | None] = mapped_column(Money)
    authority: Mapped[str] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(default=False)
    verified_by: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None]


class OAuthState(Base):
    __tablename__ = "oauth_state"
    nonce: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_oid: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    used_at: Mapped[datetime | None]


class QboRealmRegistry(Base):
    __tablename__ = "qbo_realm_registry"
    realm_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Tenant(Base):
    __tablename__ = "tenant"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text)
    ignition_link: Mapped[str] = mapped_column(Text, default="")
    sharepoint_folder: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default="active")
    kind: Mapped[str] = mapped_column(Text, default="family")
    parent_deal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class TenantLink(Base):
    """A family owns a company; a deal has a target company and client parties."""

    __tablename__ = "tenant_link"
    id: Mapped[uuid.UUID] = _uuid_pk()
    from_tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    to_tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    relation: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, default="")
    inherit: Mapped[bool] = mapped_column(default=False)
    pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class TenantMember(Base):
    __tablename__ = "tenant_member"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    user_oid: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text, default="")
    plan_role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Entity(Base):
    __tablename__ = "entity"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    legal_name: Mapped[str] = mapped_column(Text)
    ein_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    return_form: Mapped[str] = mapped_column(Text)
    fye_month: Mapped[int]
    books_source: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, default="")
    sstb: Mapped[bool] = mapped_column(default=False)
    ptet_elected: Mapped[bool] = mapped_column(default=False)
    diagram_x: Mapped[float | None]
    diagram_y: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Taxpayer(Base):
    __tablename__ = "taxpayer"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    display_name: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    filing_status: Mapped[str] = mapped_column(Text)
    ssn_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(Text, default="")
    diagram_x: Mapped[float | None]
    diagram_y: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class OutsideOwner(Base):
    """A party that owns part of a client entity but is not modeled in the plan."""

    __tablename__ = "outside_owner"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    name: Mapped[str] = mapped_column(Text)
    owner_type: Mapped[str] = mapped_column(Text, default="other")
    note: Mapped[str] = mapped_column(Text, default="")
    diagram_x: Mapped[float | None]
    diagram_y: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Ownership(Base):
    __tablename__ = "ownership"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    owner_taxpayer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("taxpayer.id"))
    owner_entity_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entity.id"))
    owner_outside_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("outside_owner.id"))
    owned_entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    profit_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    material_participation: Mapped[bool] = mapped_column(default=True)
    limited_partner: Mapped[bool] = mapped_column(default=False)


class QboConnection(Base):
    __tablename__ = "qbo_connection"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"), unique=True)
    realm_id: Mapped[str] = mapped_column(Text)
    company_name: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text)
    connected_by: Mapped[str] = mapped_column(Text)
    connected_by_name: Mapped[str] = mapped_column(Text, default="")
    connected_on: Mapped[datetime] = mapped_column(default=_now)
    last_sync_at: Mapped[datetime | None]
    last_refresh_at: Mapped[datetime | None]
    last_error: Mapped[str] = mapped_column(Text, default="")
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)


class Plan(Base):
    __tablename__ = "plan"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    tax_year: Mapped[int]
    status: Mapped[str] = mapped_column(Text, default="draft")
    ytd_period_end: Mapped[date]
    basis: Mapped[str] = mapped_column(Text, default="Accrual")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class ImportBatch(Base):
    __tablename__ = "import_batch"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    source: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(default=0)
    hash: Mapped[str] = mapped_column(Text, default="")
    as_of_py_fye: Mapped[date]
    as_of_py_ytd: Mapped[date]
    as_of_cy_ytd: Mapped[date]
    error: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    committed_at: Mapped[datetime | None]


class Account(Base):
    __tablename__ = "account"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    source_account_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    acct_type: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(default=True)
    tax_category_code: Mapped[str | None] = mapped_column(ForeignKey("tax_category.code"))
    suggested_category_code: Mapped[str | None] = mapped_column(ForeignKey("tax_category.code"))
    fin_group: Mapped[str | None] = mapped_column(Text)


class TbLine(Base):
    __tablename__ = "tb_line"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batch.id"))
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    as_of: Mapped[date]
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"))
    debit: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))


class ProjectionLine(Base):
    __tablename__ = "projection_line"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    tax_category_code: Mapped[str] = mapped_column(ForeignKey("tax_category.code"))
    method: Mapped[str] = mapped_column(Text)
    fixed_monthly: Mapped[Decimal | None] = mapped_column(Money)


class ManualAdjustment(Base):
    __tablename__ = "manual_adjustment"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    target_kind: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entity.id"))
    tax_category_code: Mapped[str | None] = mapped_column(ForeignKey("tax_category.code"))
    taxpayer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("taxpayer.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text, default="Assumption")
    source_note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class BookTaxItem(Base):
    __tablename__ = "book_tax_item"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id"))
    m1_line: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)
    authority: Mapped[str] = mapped_column(Text)
    reversal_year: Mapped[int | None]


class CalcRun(Base):
    __tablename__ = "calc_run"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    snapshot_hash: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    results: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rates_verified: Mapped[bool]
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Deliverable(Base):
    __tablename__ = "deliverable"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    calc_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calc_run.id"))
    version: Mapped[int]
    status: Mapped[str] = mapped_column(Text)
    is_draft: Mapped[bool] = mapped_column(default=True)
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary)
    error: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    shared_at: Mapped[datetime | None]
    shared_by: Mapped[str] = mapped_column(Text, default="")


class AuditEvent(Base):
    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("tenant.id"))
    user_oid: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[str] = mapped_column(Text, default="")
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ip: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(default=_now)


class PlanInput(Base):
    __tablename__ = "plan_input"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id"))
    scope: Mapped[str] = mapped_column(Text)
    taxpayer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("taxpayer.id"))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entity.id"))
    key: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)
    note: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class AssistantThread(Base):
    __tablename__ = "assistant_thread"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plan.id"))
    user_oid: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="idle")
    activity: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class AssistantMessage(Base):
    __tablename__ = "assistant_message"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_thread.id"))
    seq: Mapped[int]
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class AssistantProposal(Base):
    __tablename__ = "assistant_proposal"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_thread.id"))
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plan.id"))
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(Text)
    args: Mapped[Any] = mapped_column(JSONB)
    summary: Mapped[str] = mapped_column(Text)
    changes: Mapped[Any] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(Text, default="pending")
    error: Mapped[str] = mapped_column(Text, default="")
    reported: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    decided_at: Mapped[datetime | None]
    decided_by: Mapped[str | None] = mapped_column(Text)


class AssistantFile(Base):
    __tablename__ = "assistant_file"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_thread.id"))
    name: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    size: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    text_content: Mapped[str] = mapped_column(Text, default="")
    sent: Mapped[bool] = mapped_column(default=False)
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class AssetClassRow(Base):
    """MACRS class parameters (seed/asset_classes.csv), firm-wide like the rate table."""

    __tablename__ = "asset_class"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text)
    recovery_years: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    method: Mapped[str] = mapped_column(Text)
    convention: Mapped[str] = mapped_column(Text)
    property_type: Mapped[str] = mapped_column(Text)
    bonus_eligible: Mapped[bool]
    sec179_eligible: Mapped[bool]
    sort_order: Mapped[int] = mapped_column(default=0)
    authority: Mapped[str] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(default=False)


class FixedAsset(Base):
    __tablename__ = "fixed_asset"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    description: Mapped[str] = mapped_column(Text)
    class_key: Mapped[str] = mapped_column(Text, ForeignKey("asset_class.key"))
    cost: Mapped[Decimal] = mapped_column(Money)
    placed_in_service: Mapped[date]
    sec179: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    bonus_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    bonus_elect_out: Mapped[bool] = mapped_column(default=False)
    disposed_on: Mapped[date | None]
    sale_price: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    note: Mapped[str] = mapped_column(Text, default="")
    book_method: Mapped[str] = mapped_column(Text, default="tax")
    book_life_months: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class MultiYearProjection(Base):
    __tablename__ = "multiyear_projection"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plan.id", ondelete="CASCADE"))
    settings: Mapped[Any] = mapped_column(JSONB, default=dict)
    result: Mapped[Any | None] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(Text, default="")
    computed_at: Mapped[datetime | None]
    computed_by: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class FinPeriod(Base):
    __tablename__ = "fin_period"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    period_end: Mapped[date]
    source: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(default=0)
    loaded_at: Mapped[datetime] = mapped_column(default=_now)
    loaded_by: Mapped[str] = mapped_column(Text, default="")


class FinBalance(Base):
    __tablename__ = "fin_balance"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    period_end: Mapped[date]
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    balance: Mapped[Decimal] = mapped_column(Money)


class ClosePeriod(Base):
    __tablename__ = "close_period"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    period_end: Mapped[date]
    status: Mapped[str] = mapped_column(Text, default="open")
    closed_by: Mapped[str] = mapped_column(Text, default="")
    closed_at: Mapped[datetime | None]
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class CloseTask(Base):
    __tablename__ = "close_task"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    close_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("close_period.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(default=0)
    section: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    due_day: Mapped[int] = mapped_column(default=5)
    assignee: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(Text, default="")
    check_key: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default="open")
    prepared_by: Mapped[str] = mapped_column(Text, default="")
    prepared_at: Mapped[datetime | None]
    reviewed_by: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime | None]
    notes: Mapped[str] = mapped_column(Text, default="")


class FinMeasurable(Base):
    __tablename__ = "fin_measurable"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(Text)
    metric_key: Mapped[str] = mapped_column(Text, default="")
    unit: Mapped[str] = mapped_column(Text, default="number")
    goal: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    op: Mapped[str] = mapped_column(Text, default=">=")
    grain: Mapped[str] = mapped_column(Text, default="weekly")
    position: Mapped[int] = mapped_column(default=0)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class FinMeasurableValue(Base):
    __tablename__ = "fin_measurable_value"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    measurable_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("fin_measurable.id", ondelete="CASCADE")
    )
    period_end: Mapped[date]
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    note: Mapped[str] = mapped_column(Text, default="")


class FinSettings(Base):
    __tablename__ = "fin_settings"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    data: Mapped[Any] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=_now)
    updated_by: Mapped[str] = mapped_column(Text, default="")


class QofeAdjustment(Base):
    __tablename__ = "qofe_adjustment"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    entity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    period_end: Mapped[date]
    category: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)
    support: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


def owner_kind(o: Ownership) -> str:
    """Which owner column a share row uses: taxpayer, entity or outside."""
    if o.owner_taxpayer_id:
        return "taxpayer"
    return "outside" if o.owner_outside_id else "entity"


class Deal(Base):
    __tablename__ = "deal"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    side: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="active")
    description: Mapped[str] = mapped_column(Text, default="")
    dates: Mapped[Any] = mapped_column(JSONB, default=dict)
    terms: Mapped[Any] = mapped_column(JSONB, default=dict)
    nwc: Mapped[Any] = mapped_column(JSONB, default=dict)
    structure: Mapped[Any] = mapped_column(JSONB, default=dict)
    valuation_inputs: Mapped[Any] = mapped_column(JSONB, default=dict)
    dscr_inputs: Mapped[Any] = mapped_column(JSONB, default=dict)
    tax_inputs: Mapped[Any] = mapped_column(JSONB, default=dict)
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class DealRequest(Base):
    __tablename__ = "deal_request"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    position: Mapped[int] = mapped_column(default=0)
    category: Mapped[str] = mapped_column(Text)
    request: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default="requested")
    due_date: Mapped[date | None]
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class DealAdjustment(Base):
    """A diligence adjustment to the target's EBITDA, on top of the company's own."""

    __tablename__ = "deal_adjustment"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    period_end: Mapped[date]
    category: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)
    support: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class DealValuation(Base):
    __tablename__ = "deal_valuation"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    as_of: Mapped[date]
    method: Mapped[str] = mapped_column(Text, default="multiple")
    ebitda: Mapped[Decimal | None] = mapped_column(Money)
    multiple: Mapped[Decimal | None] = mapped_column(Numeric(9, 3))
    enterprise_value: Mapped[Decimal] = mapped_column(Money)
    equity_value: Mapped[Decimal | None] = mapped_column(Money)
    source: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class DealSnapshot(Base):
    __tablename__ = "deal_snapshot"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    label: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[Any] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class TaxReturn(Base):
    """A compliance engagement: one entity return or one individual return for a tax year."""

    __tablename__ = "tax_return"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    tax_year: Mapped[int]
    kind: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("entity.id", ondelete="CASCADE"))
    taxpayer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("taxpayer.id", ondelete="CASCADE")
    )
    return_form: Mapped[str] = mapped_column(Text)
    period_end: Mapped[date]
    status: Mapped[str] = mapped_column(Text, default="in_prep")
    preparer: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(Text, default="")
    due_date: Mapped[date | None]
    prior_dat: Mapped[bytes | None] = mapped_column(LargeBinary)
    prior_dat_name: Mapped[str] = mapped_column(Text, default="")
    prior_dat_at: Mapped[datetime | None] = mapped_column()
    settings: Mapped[Any] = mapped_column(JSONB, default=dict)
    signoffs: Mapped[Any] = mapped_column(JSONB, default=dict)
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class WpAje(Base):
    __tablename__ = "wp_aje"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    return_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tax_return.id", ondelete="CASCADE"))
    number: Mapped[int]
    description: Mapped[str] = mapped_column(Text)
    lines: Mapped[Any] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class WpBookTax(Base):
    __tablename__ = "wp_book_tax"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    return_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tax_return.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(default=0)
    description: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    m1_line: Mapped[str] = mapped_column(Text)
    m3_line: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(Money)
    beginning_cumulative: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    book_amount: Mapped[Decimal | None] = mapped_column(Money)
    authority: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class WpDocItem(Base):
    __tablename__ = "wp_doc_item"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    return_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tax_return.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(default=0)
    item_key: Mapped[str] = mapped_column(Text, default="custom")
    category: Mapped[str] = mapped_column(Text, default="Other")
    name: Mapped[str] = mapped_column(Text)
    payer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default="requested")
    data: Mapped[Any] = mapped_column(JSONB, default=dict)
    linked_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(default=_now)


class WpDocument(Base):
    __tablename__ = "wp_document"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    return_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tax_return.id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("wp_doc_item.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(Text)
    size: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by: Mapped[str] = mapped_column(Text, default="")
    sp_status: Mapped[str] = mapped_column(Text, default="")
    sp_item_id: Mapped[str] = mapped_column(Text, default="")
    sp_url: Mapped[str] = mapped_column(Text, default="")
    sp_error: Mapped[str] = mapped_column(Text, default="")
    sp_synced_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(default=_now)


class WpBinder(Base):
    __tablename__ = "wp_binder"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    return_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tax_return.id", ondelete="CASCADE"))
    version: Mapped[int]
    status: Mapped[str] = mapped_column(Text, default="queued")
    pdf: Mapped[bytes | None] = mapped_column(LargeBinary)
    pages: Mapped[int] = mapped_column(default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(Text, default="")
    sp_status: Mapped[str] = mapped_column(Text, default="")
    sp_item_id: Mapped[str] = mapped_column(Text, default="")
    sp_url: Mapped[str] = mapped_column(Text, default="")
    sp_error: Mapped[str] = mapped_column(Text, default="")
    sp_synced_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(default=_now)


class PortalComment(Base):
    """A comment or input on one section of the client portal, from the client or the firm."""

    __tablename__ = "portal_comment"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    section: Mapped[str] = mapped_column(Text)
    section_label: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text)
    author_oid: Mapped[str] = mapped_column(Text)
    author_name: Mapped[str] = mapped_column(Text, default="")
    author_kind: Mapped[str] = mapped_column(Text)
    resolved_at: Mapped[datetime | None]
    resolved_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)


class PortalLogin(Base):
    """A client sign-in request by email: a one-time code or a magic link. Firm-level table."""

    __tablename__ = "portal_login"
    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    secret_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    sent: Mapped[bool] = mapped_column(default=False)
    ip: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=_now)
