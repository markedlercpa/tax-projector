"""Record assistant: a chat thread not tied to a plan (deals), one per record and user.

Revision ID: 0012
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
ALTER TABLE assistant_thread ALTER COLUMN plan_id DROP NOT NULL;
ALTER TABLE assistant_proposal ALTER COLUMN plan_id DROP NOT NULL;
CREATE UNIQUE INDEX assistant_thread_record_user
  ON assistant_thread (tenant_id, user_oid) WHERE plan_id IS NULL;
"""
    )


def downgrade() -> None:
    op.execute(
        """
DELETE FROM assistant_thread WHERE plan_id IS NULL;
DROP INDEX assistant_thread_record_user;
ALTER TABLE assistant_proposal ALTER COLUMN plan_id SET NOT NULL;
ALTER TABLE assistant_thread ALTER COLUMN plan_id SET NOT NULL;
"""
    )
