"""Outside owners: parties that hold a share of a client entity but are not modeled in the plan
(an outside corporation, investor or fund). They need no owner above them.

Revision ID: 0006
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE outside_owner (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  owner_type text NOT NULL DEFAULT 'other' CHECK (owner_type IN
    ('corporation','individual','partnership','trust','tax_exempt','foreign','other')),
  note text NOT NULL DEFAULT '',
  diagram_x double precision,
  diagram_y double precision,
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE outside_owner ENABLE ROW LEVEL SECURITY;
ALTER TABLE outside_owner FORCE ROW LEVEL SECURITY;
CREATE POLICY outside_owner_tenant ON outside_owner USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_outside_owner_tenant ON outside_owner(tenant_id);

ALTER TABLE ownership ADD COLUMN owner_outside_id uuid REFERENCES outside_owner(id);
ALTER TABLE ownership DROP CONSTRAINT ownership_one_owner;
ALTER TABLE ownership ADD CONSTRAINT ownership_one_owner CHECK (
  (owner_taxpayer_id IS NOT NULL)::int + (owner_entity_id IS NOT NULL)::int
  + (owner_outside_id IS NOT NULL)::int = 1);
ALTER TABLE ownership ADD CONSTRAINT ownership_outside_owner_unique
  UNIQUE (owner_outside_id, owned_entity_id);
"""
    )


def downgrade() -> None:
    op.execute(
        """
DELETE FROM ownership WHERE owner_outside_id IS NOT NULL;
ALTER TABLE ownership DROP CONSTRAINT ownership_outside_owner_unique;
ALTER TABLE ownership DROP CONSTRAINT ownership_one_owner;
ALTER TABLE ownership DROP COLUMN owner_outside_id;
ALTER TABLE ownership ADD CONSTRAINT ownership_one_owner
  CHECK ((owner_taxpayer_id IS NULL) <> (owner_entity_id IS NULL));
DROP TABLE outside_owner;
"""
    )
