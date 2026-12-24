"""SharePoint copies of tax documents and binders; prior-year CCH recall file on returns.

Revision ID: 0014
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

SYNC = """
  ADD COLUMN sp_status text NOT NULL DEFAULT '',
  ADD COLUMN sp_item_id text NOT NULL DEFAULT '',
  ADD COLUMN sp_url text NOT NULL DEFAULT '',
  ADD COLUMN sp_error text NOT NULL DEFAULT '',
  ADD COLUMN sp_synced_at timestamptz
"""


def upgrade() -> None:
    op.execute("ALTER TABLE tenant ADD COLUMN sharepoint_folder text NOT NULL DEFAULT ''")
    op.execute(f"ALTER TABLE wp_document {SYNC}")
    op.execute(f"ALTER TABLE wp_binder {SYNC}")
    op.execute(
        """
        ALTER TABLE tax_return
          ADD COLUMN prior_dat bytea,
          ADD COLUMN prior_dat_name text NOT NULL DEFAULT '',
          ADD COLUMN prior_dat_at timestamptz
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE tax_return DROP COLUMN prior_dat, DROP COLUMN prior_dat_name, "
        "DROP COLUMN prior_dat_at"
    )
    for t in ("wp_binder", "wp_document"):
        op.execute(
            f"ALTER TABLE {t} DROP COLUMN sp_status, DROP COLUMN sp_item_id, "
            "DROP COLUMN sp_url, DROP COLUMN sp_error, DROP COLUMN sp_synced_at"
        )
    op.execute("ALTER TABLE tenant DROP COLUMN sharepoint_folder")
