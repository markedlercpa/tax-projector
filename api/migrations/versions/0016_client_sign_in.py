"""Client sign-in by emailed code or magic link (one row per request, single use).

Revision ID: 0016
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE portal_login (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('link','code')),
  secret_hash text NOT NULL,
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  attempts int NOT NULL DEFAULT 0,
  sent boolean NOT NULL DEFAULT false,
  ip text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_portal_login_email ON portal_login(email, created_at);
CREATE UNIQUE INDEX ix_portal_login_secret ON portal_login(secret_hash);
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE portal_login;")
