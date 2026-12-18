"""Fixed asset register, asset classes and the multi-year projector.

Revision ID: 0008
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE asset_class (
  key text PRIMARY KEY,
  label text NOT NULL,
  recovery_years numeric(6,2) NOT NULL CHECK (recovery_years >= 0),
  method text NOT NULL CHECK (method IN ('200DB','150DB','SL','AMORT','NONE')),
  convention text NOT NULL CHECK (convention IN ('HY','MM','AM','NONE')),
  property_type text NOT NULL CHECK (property_type IN ('personal','real','intangible','land')),
  bonus_eligible boolean NOT NULL,
  sec179_eligible boolean NOT NULL,
  sort_order integer NOT NULL DEFAULT 0,
  authority text NOT NULL CHECK (length(authority) > 0),
  verified boolean NOT NULL DEFAULT false
);

CREATE TABLE fixed_asset (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
  description text NOT NULL CHECK (length(description) BETWEEN 1 AND 200),
  class_key text NOT NULL REFERENCES asset_class(key),
  cost numeric(18,2) NOT NULL CHECK (cost >= 0),
  placed_in_service date NOT NULL,
  sec179 numeric(18,2) NOT NULL DEFAULT 0 CHECK (sec179 >= 0),
  bonus_pct numeric(7,4) CHECK (bonus_pct IS NULL OR (bonus_pct >= 0 AND bonus_pct <= 100)),
  bonus_elect_out boolean NOT NULL DEFAULT false,
  disposed_on date,
  sale_price numeric(18,2) NOT NULL DEFAULT 0 CHECK (sale_price >= 0),
  note text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (disposed_on IS NULL OR disposed_on >= placed_in_service)
);
ALTER TABLE fixed_asset ENABLE ROW LEVEL SECURITY;
ALTER TABLE fixed_asset FORCE ROW LEVEL SECURITY;
CREATE POLICY fixed_asset_tenant ON fixed_asset USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_fixed_asset_tenant ON fixed_asset(tenant_id);
CREATE INDEX ix_fixed_asset_entity ON fixed_asset(entity_id);

CREATE TABLE multiyear_projection (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL UNIQUE REFERENCES plan(id) ON DELETE CASCADE,
  settings jsonb NOT NULL DEFAULT '{}'::jsonb,
  result jsonb,
  snapshot_hash text NOT NULL DEFAULT '',
  computed_at timestamptz,
  computed_by text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE multiyear_projection ENABLE ROW LEVEL SECURITY;
ALTER TABLE multiyear_projection FORCE ROW LEVEL SECURITY;
CREATE POLICY multiyear_projection_tenant ON multiyear_projection
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_multiyear_projection_tenant ON multiyear_projection(tenant_id);
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE multiyear_projection; DROP TABLE fixed_asset; DROP TABLE asset_class;")
