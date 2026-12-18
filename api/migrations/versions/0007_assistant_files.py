"""Files attached to plan assistant messages.

Revision ID: 0007
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE assistant_file (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  thread_id uuid NOT NULL REFERENCES assistant_thread(id) ON DELETE CASCADE,
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  media_type text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf','image','text')),
  size integer NOT NULL CHECK (size > 0),
  data bytea NOT NULL,
  text_content text NOT NULL DEFAULT '',
  sent boolean NOT NULL DEFAULT false,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE assistant_file ENABLE ROW LEVEL SECURITY;
ALTER TABLE assistant_file FORCE ROW LEVEL SECURITY;
CREATE POLICY assistant_file_tenant ON assistant_file USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_assistant_file_tenant ON assistant_file(tenant_id);
CREATE INDEX ix_assistant_file_thread ON assistant_file(thread_id);
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE assistant_file;")
