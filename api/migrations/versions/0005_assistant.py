"""Plan assistant: one chat thread per plan and user, its messages, and proposed changes
that wait for the user to apply them.

Revision ID: 0005
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE assistant_thread (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  user_oid text NOT NULL,
  status text NOT NULL DEFAULT 'idle' CHECK (status IN ('idle','running','error')),
  activity text NOT NULL DEFAULT '',
  error text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (plan_id, user_oid)
);
CREATE TABLE assistant_message (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  thread_id uuid NOT NULL REFERENCES assistant_thread(id) ON DELETE CASCADE,
  seq integer NOT NULL,
  role text NOT NULL CHECK (role IN ('user','assistant')),
  content jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (thread_id, seq)
);
CREATE TABLE assistant_proposal (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  thread_id uuid NOT NULL REFERENCES assistant_thread(id) ON DELETE CASCADE,
  plan_id uuid NOT NULL REFERENCES plan(id),
  number integer NOT NULL,
  kind text NOT NULL,
  args jsonb NOT NULL,
  summary text NOT NULL,
  changes jsonb NOT NULL DEFAULT '[]'::jsonb,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','applied','rejected','failed')),
  error text NOT NULL DEFAULT '',
  reported boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  decided_by text,
  UNIQUE (thread_id, number)
);
"""
    )
    for t in ("assistant_thread", "assistant_message", "assistant_proposal"):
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
    op.execute(
        "DROP TABLE assistant_proposal; DROP TABLE assistant_message; DROP TABLE assistant_thread;"
    )
