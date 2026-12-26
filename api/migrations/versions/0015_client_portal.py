"""Client portal: client members, deliverables shared with the client, section comments.

Revision ID: 0015
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
ALTER TABLE tenant_member DROP CONSTRAINT IF EXISTS tenant_member_plan_role_check;
ALTER TABLE tenant_member ADD CONSTRAINT tenant_member_plan_role_check
  CHECK (plan_role IN ('partner','manager','preparer','viewer','client'));

ALTER TABLE deliverable
  ADD COLUMN shared_at timestamptz,
  ADD COLUMN shared_by text NOT NULL DEFAULT '';

CREATE TABLE portal_comment (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  section text NOT NULL,
  section_label text NOT NULL DEFAULT '',
  body text NOT NULL CHECK (length(body) BETWEEN 1 AND 5000),
  author_oid text NOT NULL,
  author_name text NOT NULL DEFAULT '',
  author_kind text NOT NULL CHECK (author_kind IN ('client','firm')),
  resolved_at timestamptz,
  resolved_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_portal_comment_tenant ON portal_comment(tenant_id, section, created_at);
ALTER TABLE portal_comment ENABLE ROW LEVEL SECURITY;
ALTER TABLE portal_comment FORCE ROW LEVEL SECURITY;
CREATE POLICY portal_comment_read ON portal_comment FOR SELECT
  USING (tenant_id = ANY(app_read_tenants()));
CREATE POLICY portal_comment_insert ON portal_comment FOR INSERT
  WITH CHECK (tenant_id = ANY(app_write_tenants()));
CREATE POLICY portal_comment_update ON portal_comment FOR UPDATE
  USING (tenant_id = ANY(app_write_tenants())) WITH CHECK (tenant_id = ANY(app_write_tenants()));
CREATE POLICY portal_comment_delete ON portal_comment FOR DELETE
  USING (tenant_id = ANY(app_write_tenants()));
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE portal_comment;")
    op.execute("ALTER TABLE deliverable DROP COLUMN shared_at, DROP COLUMN shared_by;")
    op.execute("DELETE FROM tenant_member WHERE plan_role = 'client';")
    op.execute(
        "ALTER TABLE tenant_member DROP CONSTRAINT tenant_member_plan_role_check;"
        " ALTER TABLE tenant_member ADD CONSTRAINT tenant_member_plan_role_check"
        " CHECK (plan_role IN ('partner','manager','preparer','viewer'));"
    )
