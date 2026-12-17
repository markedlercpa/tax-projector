"""Allow Form 1065 and Form 1120 entities and the guaranteed payment category rule.

Revision ID: 0002
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE entity DROP CONSTRAINT entity_return_form_check")
    op.execute(
        "ALTER TABLE entity ADD CONSTRAINT entity_return_form_check "
        "CHECK (return_form IN ('1120-S','1065','1120'))"
    )
    op.execute("ALTER TABLE tax_category DROP CONSTRAINT tax_category_m1_rule_check")
    op.execute(
        "ALTER TABLE tax_category ADD CONSTRAINT tax_category_m1_rule_check "
        "CHECK (m1_rule IN ('none','meals','entertainment','guaranteed_payment'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM tax_category WHERE m1_rule = 'guaranteed_payment'")
    op.execute("ALTER TABLE tax_category DROP CONSTRAINT tax_category_m1_rule_check")
    op.execute(
        "ALTER TABLE tax_category ADD CONSTRAINT tax_category_m1_rule_check "
        "CHECK (m1_rule IN ('none','meals','entertainment'))"
    )
    op.execute("ALTER TABLE entity DROP CONSTRAINT entity_return_form_check")
    op.execute(
        "ALTER TABLE entity ADD CONSTRAINT entity_return_form_check "
        "CHECK (return_form IN ('1120-S'))"
    )
