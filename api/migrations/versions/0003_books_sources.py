"""Allow file import and manual entry as books sources for entities without QuickBooks.

Revision ID: 0003
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE entity DROP CONSTRAINT entity_books_source_check")
    op.execute(
        "ALTER TABLE entity ADD CONSTRAINT entity_books_source_check "
        "CHECK (books_source IN ('qbo','import','manual'))"
    )
    op.execute("ALTER TABLE import_batch DROP CONSTRAINT import_batch_source_check")
    op.execute(
        "ALTER TABLE import_batch ADD CONSTRAINT import_batch_source_check "
        "CHECK (source IN ('qbo','synthetic_seed','import','manual'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE import_batch DROP CONSTRAINT import_batch_source_check")
    op.execute(
        "ALTER TABLE import_batch ADD CONSTRAINT import_batch_source_check "
        "CHECK (source IN ('qbo','synthetic_seed'))"
    )
    op.execute("ALTER TABLE entity DROP CONSTRAINT entity_books_source_check")
    op.execute(
        "ALTER TABLE entity ADD CONSTRAINT entity_books_source_check "
        "CHECK (books_source IN ('qbo'))"
    )
