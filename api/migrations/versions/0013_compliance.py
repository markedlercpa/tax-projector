"""Tax compliance workpapers: business returns (trial balance, adjusting entries, book-to-tax,
apportionment, basis) and individual returns (document items, uploads, prep binder).

Revision ID: 0013
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

TABLES = ["tax_return", "wp_aje", "wp_book_tax", "wp_doc_item", "wp_document", "wp_binder"]

DDL = """
CREATE TABLE tax_return (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  tax_year int NOT NULL,
  kind text NOT NULL CHECK (kind IN ('business','individual')),
  entity_id uuid REFERENCES entity(id) ON DELETE CASCADE,
  taxpayer_id uuid REFERENCES taxpayer(id) ON DELETE CASCADE,
  return_form text NOT NULL,
  period_end date NOT NULL,
  status text NOT NULL DEFAULT 'in_prep'
    CHECK (status IN ('in_prep','in_review','ready','filed')),
  preparer text NOT NULL DEFAULT '',
  reviewer text NOT NULL DEFAULT '',
  due_date date,
  settings jsonb NOT NULL DEFAULT '{}',
  signoffs jsonb NOT NULL DEFAULT '{}',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'business') = (entity_id IS NOT NULL)),
  CHECK ((kind = 'individual') = (taxpayer_id IS NOT NULL))
);
CREATE UNIQUE INDEX tax_return_entity_year ON tax_return(entity_id, tax_year)
  WHERE entity_id IS NOT NULL;
CREATE UNIQUE INDEX tax_return_taxpayer_year ON tax_return(taxpayer_id, tax_year)
  WHERE taxpayer_id IS NOT NULL;

CREATE TABLE wp_aje (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  return_id uuid NOT NULL REFERENCES tax_return(id) ON DELETE CASCADE,
  number int NOT NULL,
  description text NOT NULL,
  lines jsonb NOT NULL,
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE wp_book_tax (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  return_id uuid NOT NULL REFERENCES tax_return(id) ON DELETE CASCADE,
  position int NOT NULL DEFAULT 0,
  description text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('temporary','permanent')),
  m1_line text NOT NULL,
  m3_line text NOT NULL DEFAULT '',
  amount numeric(18,2) NOT NULL,
  beginning_cumulative numeric(18,2) NOT NULL DEFAULT 0,
  book_amount numeric(18,2),
  authority text NOT NULL,
  note text NOT NULL DEFAULT '',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE wp_doc_item (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  return_id uuid NOT NULL REFERENCES tax_return(id) ON DELETE CASCADE,
  position int NOT NULL DEFAULT 0,
  item_key text NOT NULL DEFAULT 'custom',
  category text NOT NULL DEFAULT 'Other',
  name text NOT NULL,
  payer text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'requested'
    CHECK (status IN ('requested','received','reviewed','na')),
  data jsonb NOT NULL DEFAULT '{}',
  linked_entity_id uuid,
  note text NOT NULL DEFAULT '',
  updated_by text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE wp_document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  return_id uuid NOT NULL REFERENCES tax_return(id) ON DELETE CASCADE,
  item_id uuid REFERENCES wp_doc_item(id) ON DELETE SET NULL,
  name text NOT NULL,
  media_type text NOT NULL,
  size int NOT NULL,
  data bytea NOT NULL,
  uploaded_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE wp_binder (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  return_id uuid NOT NULL REFERENCES tax_return(id) ON DELETE CASCADE,
  version int NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','ready','failed')),
  pdf bytea,
  pages int NOT NULL DEFAULT 0,
  error text NOT NULL DEFAULT '',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE fixed_asset ADD COLUMN book_method text NOT NULL DEFAULT 'tax'
  CHECK (book_method IN ('tax','sl','none'));
ALTER TABLE fixed_asset ADD COLUMN book_life_months int;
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
    op.execute("ALTER TABLE fixed_asset DROP COLUMN book_life_months;")
    op.execute("ALTER TABLE fixed_asset DROP COLUMN book_method;")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t};")
