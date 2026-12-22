"""Accounting and finance: monthly balances, month-end close, scorecard, settings, QofE.

Revision ID: 0009
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TENANT_TABLES = [
    "fin_balance",
    "fin_period",
    "close_period",
    "close_task",
    "fin_measurable",
    "fin_measurable_value",
    "fin_settings",
    "qofe_adjustment",
]
GROUPS = (
    "'revenue','cogs','opex','depreciation','other_income','other_expense','interest',"
    "'income_tax','cash','ar','inventory','other_current_assets','fixed_assets','other_assets',"
    "'ap','credit_cards','accrued_liabilities','deferred_revenue','current_debt',"
    "'long_term_debt','equity'"
)


def upgrade() -> None:
    op.execute(
        f"""
ALTER TABLE account ADD COLUMN fin_group text CHECK (fin_group IS NULL OR fin_group IN ({GROUPS}));

CREATE TABLE fin_period (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  period_end date NOT NULL,
  source text NOT NULL CHECK (source IN ('qbo','import','manual')),
  row_count integer NOT NULL DEFAULT 0,
  loaded_at timestamptz NOT NULL DEFAULT now(),
  loaded_by text NOT NULL DEFAULT '',
  UNIQUE (entity_id, period_end)
);

CREATE TABLE fin_balance (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  period_end date NOT NULL,
  account_id uuid NOT NULL REFERENCES account(id) ON DELETE CASCADE,
  balance numeric(18,2) NOT NULL,
  UNIQUE (entity_id, period_end, account_id)
);
CREATE INDEX ix_fin_balance_entity_period ON fin_balance(entity_id, period_end);

CREATE TABLE close_period (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  period_end date NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  closed_by text NOT NULL DEFAULT '',
  closed_at timestamptz,
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (entity_id, period_end)
);

CREATE TABLE close_task (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  close_id uuid NOT NULL REFERENCES close_period(id) ON DELETE CASCADE,
  position integer NOT NULL DEFAULT 0,
  section text NOT NULL CHECK (length(section) BETWEEN 1 AND 80),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  description text NOT NULL DEFAULT '',
  due_day integer NOT NULL DEFAULT 5 CHECK (due_day BETWEEN 0 AND 60),
  assignee text NOT NULL DEFAULT '',
  reviewer text NOT NULL DEFAULT '',
  check_key text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','in_progress','prepared','reviewed','na')),
  prepared_by text NOT NULL DEFAULT '',
  prepared_at timestamptz,
  reviewed_by text NOT NULL DEFAULT '',
  reviewed_at timestamptz,
  notes text NOT NULL DEFAULT ''
);
CREATE INDEX ix_close_task_close ON close_task(close_id);

CREATE TABLE fin_measurable (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid REFERENCES entity(id) ON DELETE CASCADE,
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
  owner text NOT NULL DEFAULT '',
  source text NOT NULL CHECK (source IN ('auto','manual')),
  metric_key text NOT NULL DEFAULT '',
  unit text NOT NULL DEFAULT 'number'
    CHECK (unit IN ('usd','pct','ratio','days','months','number')),
  goal numeric(18,4),
  op text NOT NULL DEFAULT '>=' CHECK (op IN ('>=','<=','=')),
  grain text NOT NULL DEFAULT 'weekly' CHECK (grain IN ('weekly','monthly')),
  position integer NOT NULL DEFAULT 0,
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (source = 'manual' OR (entity_id IS NOT NULL AND length(metric_key) > 0))
);

CREATE TABLE fin_measurable_value (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  measurable_id uuid NOT NULL REFERENCES fin_measurable(id) ON DELETE CASCADE,
  period_end date NOT NULL,
  value numeric(18,4) NOT NULL,
  note text NOT NULL DEFAULT '',
  UNIQUE (measurable_id, period_end)
);

CREATE TABLE fin_settings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('books','cash13','cash13_sources','valuation','dscr')),
  data jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by text NOT NULL DEFAULT '',
  UNIQUE (entity_id, kind)
);

CREATE TABLE qofe_adjustment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  period_end date NOT NULL,
  category text NOT NULL CHECK (category IN
    ('owner_comp','nonrecurring','non_operating','related_party','accounting','pro_forma','other')),
  label text NOT NULL CHECK (length(label) BETWEEN 1 AND 200),
  amount numeric(18,2) NOT NULL,
  support text NOT NULL DEFAULT '',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
"""
    )
    for t in TENANT_TABLES:
        op.execute(
            f"""
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_tenant ON {t} USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_{t}_tenant ON {t}(tenant_id);
"""
        )


def downgrade() -> None:
    for t in reversed(TENANT_TABLES):
        op.execute(f"DROP TABLE {t};")
    op.execute("ALTER TABLE account DROP COLUMN fin_group;")
