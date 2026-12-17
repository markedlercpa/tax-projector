"""Initial schema with row-level security.

Revision ID: 0001
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TENANT_TABLES = [
    "tenant_member",
    "entity",
    "taxpayer",
    "ownership",
    "qbo_connection",
    "plan",
    "import_batch",
    "account",
    "tb_line",
    "projection_line",
    "manual_adjustment",
    "book_tax_item",
    "calc_run",
    "deliverable",
    "audit_event",
]

DDL = """

CREATE FUNCTION app_tenant() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$;
CREATE FUNCTION app_user_oid() RETURNS text LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('app.user_oid', true), '') $$;
CREATE FUNCTION app_user_email() RETURNS text LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('app.user_email', true), '') $$;
CREATE FUNCTION app_all_tenants() RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT coalesce(current_setting('app.all_tenants', true), 'off') = 'on' $$;

-- Firm-level tables (no tenant_id, no RLS)
CREATE TABLE app_user (
  oid text PRIMARY KEY,
  email text NOT NULL DEFAULT '',
  display_name text NOT NULL DEFAULT '',
  roles text[] NOT NULL DEFAULT '{}',
  last_seen_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tax_category (
  code text PRIMARY KEY,
  name text NOT NULL,
  pl_section text NOT NULL CHECK (pl_section IN
    ('income','cogs','expense','other_income','other_expense','balance_sheet')),
  m1_rule text NOT NULL DEFAULT 'none' CHECK (m1_rule IN ('none','meals','entertainment')),
  sort_order int NOT NULL DEFAULT 0
);

CREATE TABLE tax_rate_table (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tax_year int NOT NULL,
  jurisdiction text NOT NULL,
  rate_key text NOT NULL,
  filing_status text NOT NULL DEFAULT '',
  seq int NOT NULL DEFAULT 1,
  threshold numeric(18,2),
  rate numeric(12,6),
  amount numeric(18,2),
  authority text NOT NULL CHECK (authority <> ''),
  verified boolean NOT NULL DEFAULT false,
  verified_by text,
  verified_at timestamptz,
  UNIQUE (tax_year, jurisdiction, rate_key, filing_status, seq)
);

CREATE TABLE oauth_state (
  nonce text PRIMARY KEY,
  tenant_id uuid NOT NULL,
  entity_id uuid NOT NULL,
  user_oid text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  used_at timestamptz
);

-- One realm maps to one entity across the firm. Holds ids only, no client data.
CREATE TABLE qbo_realm_registry (
  realm_id text PRIMARY KEY,
  tenant_id uuid NOT NULL,
  entity_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Tenant table: RLS on id
CREATE TABLE tenant (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  ignition_link text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'active',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tenant_member (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  user_oid text,
  email text NOT NULL,
  display_name text NOT NULL DEFAULT '',
  plan_role text NOT NULL CHECK (plan_role IN ('partner','manager','preparer','viewer')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, email)
);
CREATE INDEX ix_tenant_member_oid ON tenant_member(user_oid);
CREATE INDEX ix_tenant_member_email ON tenant_member(lower(email));

CREATE TABLE entity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  legal_name text NOT NULL,
  ein_enc bytea,
  return_form text NOT NULL CHECK (return_form IN ('1120-S')),
  fye_month int NOT NULL CHECK (fye_month BETWEEN 1 AND 12),
  books_source text NOT NULL CHECK (books_source IN ('qbo')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE taxpayer (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  display_name text NOT NULL,
  type text NOT NULL CHECK (type IN ('individual','couple')),
  filing_status text NOT NULL CHECK (filing_status IN ('mfj','single')),
  ssn_enc bytea,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ownership (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  owner_taxpayer_id uuid NOT NULL REFERENCES taxpayer(id),
  owned_entity_id uuid NOT NULL REFERENCES entity(id),
  profit_pct numeric(9,4) NOT NULL CHECK (profit_pct > 0 AND profit_pct <= 100),
  UNIQUE (owner_taxpayer_id, owned_entity_id)
);

CREATE TABLE qbo_connection (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL UNIQUE REFERENCES entity(id),
  realm_id text NOT NULL,
  company_name text NOT NULL DEFAULT '',
  status text NOT NULL CHECK (status IN ('connected','needs_reauth','disconnected')),
  connected_by text NOT NULL,
  connected_by_name text NOT NULL DEFAULT '',
  connected_on timestamptz NOT NULL DEFAULT now(),
  last_sync_at timestamptz,
  last_refresh_at timestamptz,
  last_error text NOT NULL DEFAULT '',
  refresh_token_enc bytea
);

CREATE TABLE plan (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  tax_year int NOT NULL,
  status text NOT NULL DEFAULT 'draft',
  ytd_period_end date NOT NULL,
  basis text NOT NULL DEFAULT 'Accrual' CHECK (basis IN ('Accrual','Cash')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, tax_year)
);

CREATE TABLE import_batch (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  entity_id uuid NOT NULL REFERENCES entity(id),
  source text NOT NULL CHECK (source IN ('qbo','synthetic_seed')),
  status text NOT NULL CHECK (status IN ('queued','pulled','failed','committed')),
  row_count int NOT NULL DEFAULT 0,
  hash text NOT NULL DEFAULT '',
  as_of_py_fye date NOT NULL,
  as_of_py_ytd date NOT NULL,
  as_of_cy_ytd date NOT NULL,
  error text NOT NULL DEFAULT '',
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  committed_at timestamptz
);

CREATE TABLE account (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  entity_id uuid NOT NULL REFERENCES entity(id),
  source_account_id text NOT NULL,
  name text NOT NULL,
  acct_type text NOT NULL DEFAULT '',
  active boolean NOT NULL DEFAULT true,
  tax_category_code text REFERENCES tax_category(code),
  suggested_category_code text REFERENCES tax_category(code),
  UNIQUE (entity_id, source_account_id)
);

CREATE TABLE tb_line (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  batch_id uuid NOT NULL REFERENCES import_batch(id),
  entity_id uuid NOT NULL REFERENCES entity(id),
  as_of date NOT NULL,
  account_id uuid NOT NULL REFERENCES account(id),
  debit numeric(18,2) NOT NULL DEFAULT 0,
  credit numeric(18,2) NOT NULL DEFAULT 0
);
CREATE INDEX ix_tb_line_batch ON tb_line(batch_id);

CREATE TABLE projection_line (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  entity_id uuid NOT NULL REFERENCES entity(id),
  tax_category_code text NOT NULL REFERENCES tax_category(code),
  method text NOT NULL CHECK (method IN ('annualize','py_seasonality','fixed','hold_at_py')),
  fixed_monthly numeric(18,2),
  UNIQUE (plan_id, entity_id, tax_category_code)
);

CREATE TABLE manual_adjustment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  target_kind text NOT NULL CHECK (target_kind IN ('projection','w2_wages')),
  entity_id uuid REFERENCES entity(id),
  tax_category_code text REFERENCES tax_category(code),
  taxpayer_id uuid REFERENCES taxpayer(id),
  amount numeric(18,2) NOT NULL,
  reason text NOT NULL CHECK (length(trim(reason)) > 0),
  category text NOT NULL DEFAULT 'Assumption'
    CHECK (category IN ('Assumption','Estimate','Known event')),
  source_note text NOT NULL DEFAULT '',
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((target_kind = 'projection' AND entity_id IS NOT NULL AND tax_category_code IS NOT NULL)
      OR (target_kind = 'w2_wages' AND taxpayer_id IS NOT NULL))
);

CREATE TABLE book_tax_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  entity_id uuid NOT NULL REFERENCES entity(id),
  m1_line text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('permanent','temporary')),
  amount numeric(18,2) NOT NULL,
  authority text NOT NULL CHECK (authority <> ''),
  reversal_year int
);

CREATE TABLE calc_run (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  snapshot_hash text NOT NULL,
  snapshot jsonb NOT NULL,
  results jsonb NOT NULL,
  rates_verified boolean NOT NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deliverable (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  calc_run_id uuid NOT NULL REFERENCES calc_run(id),
  version int NOT NULL,
  status text NOT NULL CHECK (status IN ('queued','ready','failed')),
  is_draft boolean NOT NULL DEFAULT true,
  pdf bytea,
  error text NOT NULL DEFAULT '',
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (plan_id, version)
);

CREATE TABLE audit_event (
  id bigserial PRIMARY KEY,
  tenant_id uuid REFERENCES tenant(id),
  user_oid text NOT NULL,
  action text NOT NULL,
  object_type text NOT NULL,
  object_id text NOT NULL DEFAULT '',
  before jsonb,
  after jsonb,
  ip text NOT NULL DEFAULT '',
  at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION audit_event_append_only() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'audit_event is append-only'; END $$;
CREATE TRIGGER audit_event_no_change BEFORE UPDATE OR DELETE ON audit_event
  FOR EACH ROW EXECUTE FUNCTION audit_event_append_only();

-- Row-level security
ALTER TABLE tenant ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON tenant FOR SELECT USING (
  id = app_tenant() OR app_all_tenants() OR id IN (
    SELECT tenant_id FROM tenant_member
    WHERE user_oid = app_user_oid() OR lower(email) = app_user_email()));
CREATE POLICY tenant_write ON tenant FOR INSERT WITH CHECK (id = app_tenant());
CREATE POLICY tenant_update ON tenant FOR UPDATE USING (id = app_tenant())
  WITH CHECK (id = app_tenant());

ALTER TABLE tenant_member ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_member FORCE ROW LEVEL SECURITY;
CREATE POLICY member_read ON tenant_member FOR SELECT USING (
  tenant_id = app_tenant() OR user_oid = app_user_oid() OR lower(email) = app_user_email());
CREATE POLICY member_insert ON tenant_member FOR INSERT WITH CHECK (tenant_id = app_tenant());
CREATE POLICY member_update ON tenant_member FOR UPDATE USING (
  tenant_id = app_tenant() OR lower(email) = app_user_email())
  WITH CHECK (tenant_id = app_tenant() OR lower(email) = app_user_email());
CREATE POLICY member_delete ON tenant_member FOR DELETE USING (tenant_id = app_tenant());

ALTER TABLE audit_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_event FORCE ROW LEVEL SECURITY;
-- Firm-level events (tenant_id null) are visible only to sessions with no tenant scope.
CREATE POLICY audit_read ON audit_event FOR SELECT USING (
  tenant_id = app_tenant() OR (tenant_id IS NULL AND app_tenant() IS NULL));
CREATE POLICY audit_insert ON audit_event FOR INSERT WITH CHECK (
  tenant_id = app_tenant() OR tenant_id IS NULL);
"""

GENERIC = """
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_tenant ON {t} USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_{t}_tenant ON {t}(tenant_id);
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TENANT_TABLES:
        if t in ("tenant_member", "audit_event"):
            op.execute(f"CREATE INDEX ix_{t}_tenant ON {t}(tenant_id);")
            continue
        op.execute(GENERIC.format(t=t))


def downgrade() -> None:
    raise NotImplementedError("Initial migration is not reversible")
