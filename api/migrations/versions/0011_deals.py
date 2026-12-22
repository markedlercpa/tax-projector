"""Deals: buyside and sellside M&A transactions and their workstreams.

Revision ID: 0011
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

TABLES = ["deal", "deal_request", "deal_adjustment", "deal_valuation", "deal_snapshot"]

DDL = """
CREATE TABLE deal (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL UNIQUE REFERENCES tenant(id),
  side text NOT NULL CHECK (side IN ('buy','sell')),
  stage text NOT NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','closed','terminated')),
  description text NOT NULL DEFAULT '',
  dates jsonb NOT NULL DEFAULT '{}',
  terms jsonb NOT NULL DEFAULT '{}',
  nwc jsonb NOT NULL DEFAULT '{}',
  structure jsonb NOT NULL DEFAULT '{}',
  valuation_inputs jsonb NOT NULL DEFAULT '{}',
  dscr_inputs jsonb NOT NULL DEFAULT '{}',
  tax_inputs jsonb NOT NULL DEFAULT '{}',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deal_request (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  position int NOT NULL DEFAULT 0,
  category text NOT NULL,
  request text NOT NULL,
  owner text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'requested'
    CHECK (status IN ('requested','received','reviewed','na')),
  due_date date,
  notes text NOT NULL DEFAULT '',
  updated_by text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deal_adjustment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  period_end date NOT NULL,
  category text NOT NULL,
  label text NOT NULL,
  amount numeric(18,2) NOT NULL,
  support text NOT NULL DEFAULT '',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deal_valuation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  as_of date NOT NULL,
  method text NOT NULL DEFAULT 'multiple',
  ebitda numeric(18,2),
  multiple numeric(9,3),
  enterprise_value numeric(18,2) NOT NULL,
  equity_value numeric(18,2),
  source text NOT NULL DEFAULT '',
  note text NOT NULL DEFAULT '',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deal_snapshot (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  label text NOT NULL DEFAULT '',
  data jsonb NOT NULL,
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(
            f"""
CREATE INDEX ix_{t}_tenant ON {t}(tenant_id);
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_read ON {t} FOR SELECT USING (tenant_id = ANY(app_read_tenants()));
CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK (tenant_id = ANY(app_write_tenants()));
CREATE POLICY {t}_update ON {t} FOR UPDATE USING (tenant_id = ANY(app_write_tenants()))
  WITH CHECK (tenant_id = ANY(app_write_tenants()));
CREATE POLICY {t}_delete ON {t} FOR DELETE USING (tenant_id = ANY(app_write_tenants()));
"""
        )


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t};")
