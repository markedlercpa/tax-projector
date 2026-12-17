"""Multi-entity structures and planning inputs.

Entities can own entities; ownership edges carry participation flags; entities gain a state,
SSTB and PTET flags, two more return forms and diagram positions; taxpayers gain a resident
state, two more filing statuses and diagram positions; separately stated categories; and a
plan_input table for owner and entity planning inputs.

Revision ID: 0004
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
ALTER TABLE entity DROP CONSTRAINT entity_return_form_check;
ALTER TABLE entity ADD CONSTRAINT entity_return_form_check
  CHECK (return_form IN ('1120-S','1065','1120','Schedule C','Disregarded'));
ALTER TABLE entity ADD COLUMN state text NOT NULL DEFAULT ''
  CHECK (state IN ('','MD','VA','DC','other'));
ALTER TABLE entity ADD COLUMN sstb boolean NOT NULL DEFAULT false;
ALTER TABLE entity ADD COLUMN ptet_elected boolean NOT NULL DEFAULT false;
ALTER TABLE entity ADD COLUMN diagram_x double precision;
ALTER TABLE entity ADD COLUMN diagram_y double precision;

ALTER TABLE taxpayer DROP CONSTRAINT taxpayer_filing_status_check;
ALTER TABLE taxpayer ADD CONSTRAINT taxpayer_filing_status_check
  CHECK (filing_status IN ('mfj','single','mfs','hoh'));
ALTER TABLE taxpayer ADD COLUMN state text NOT NULL DEFAULT ''
  CHECK (state IN ('','MD','VA','DC','other'));
ALTER TABLE taxpayer ADD COLUMN diagram_x double precision;
ALTER TABLE taxpayer ADD COLUMN diagram_y double precision;

ALTER TABLE ownership ALTER COLUMN owner_taxpayer_id DROP NOT NULL;
ALTER TABLE ownership ADD COLUMN owner_entity_id uuid REFERENCES entity(id);
ALTER TABLE ownership ADD COLUMN material_participation boolean NOT NULL DEFAULT true;
ALTER TABLE ownership ADD COLUMN limited_partner boolean NOT NULL DEFAULT false;
ALTER TABLE ownership ADD CONSTRAINT ownership_one_owner
  CHECK ((owner_taxpayer_id IS NULL) <> (owner_entity_id IS NULL));
ALTER TABLE ownership ADD CONSTRAINT ownership_not_self
  CHECK (owner_entity_id IS NULL OR owner_entity_id <> owned_entity_id);
ALTER TABLE ownership ADD CONSTRAINT ownership_entity_owner_unique
  UNIQUE (owner_entity_id, owned_entity_id);

ALTER TABLE tax_category DROP CONSTRAINT tax_category_m1_rule_check;
ALTER TABLE tax_category ADD CONSTRAINT tax_category_m1_rule_check
  CHECK (m1_rule IN ('none','meals','entertainment','guaranteed_payment','sep_interest',
    'sep_dividends','sep_capital_gain','sep_rental','sep_charitable'));


CREATE TABLE plan_input (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenant(id),
  plan_id uuid NOT NULL REFERENCES plan(id),
  scope text NOT NULL CHECK (scope IN ('taxpayer','entity','owner')),
  taxpayer_id uuid REFERENCES taxpayer(id),
  entity_id uuid REFERENCES entity(id),
  key text NOT NULL,
  amount numeric(18,2) NOT NULL,
  note text NOT NULL DEFAULT '',
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((scope = 'taxpayer' AND taxpayer_id IS NOT NULL AND entity_id IS NULL)
      OR (scope = 'entity' AND entity_id IS NOT NULL AND taxpayer_id IS NULL)
      OR (scope = 'owner' AND entity_id IS NOT NULL AND taxpayer_id IS NOT NULL))
);
CREATE UNIQUE INDEX ux_plan_input ON plan_input
  (plan_id, scope, coalesce(taxpayer_id, '00000000-0000-0000-0000-000000000000'::uuid),
   coalesce(entity_id, '00000000-0000-0000-0000-000000000000'::uuid), key);
ALTER TABLE plan_input ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_input FORCE ROW LEVEL SECURITY;
CREATE POLICY plan_input_tenant ON plan_input USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant());
CREATE INDEX ix_plan_input_tenant ON plan_input(tenant_id);
"""
    )


def downgrade() -> None:
    op.execute(
        """
DROP TABLE plan_input;
DELETE FROM tax_category WHERE m1_rule LIKE 'sep_%';
ALTER TABLE tax_category DROP CONSTRAINT tax_category_m1_rule_check;
ALTER TABLE tax_category ADD CONSTRAINT tax_category_m1_rule_check
  CHECK (m1_rule IN ('none','meals','entertainment','guaranteed_payment'));
DELETE FROM ownership WHERE owner_entity_id IS NOT NULL;
ALTER TABLE ownership DROP CONSTRAINT ownership_entity_owner_unique;
ALTER TABLE ownership DROP CONSTRAINT ownership_not_self;
ALTER TABLE ownership DROP CONSTRAINT ownership_one_owner;
ALTER TABLE ownership DROP COLUMN limited_partner;
ALTER TABLE ownership DROP COLUMN material_participation;
ALTER TABLE ownership DROP COLUMN owner_entity_id;
ALTER TABLE ownership ALTER COLUMN owner_taxpayer_id SET NOT NULL;
ALTER TABLE taxpayer DROP COLUMN diagram_y;
ALTER TABLE taxpayer DROP COLUMN diagram_x;
ALTER TABLE taxpayer DROP COLUMN state;
ALTER TABLE taxpayer DROP CONSTRAINT taxpayer_filing_status_check;
ALTER TABLE taxpayer ADD CONSTRAINT taxpayer_filing_status_check
  CHECK (filing_status IN ('mfj','single'));
ALTER TABLE entity DROP COLUMN diagram_y;
ALTER TABLE entity DROP COLUMN diagram_x;
ALTER TABLE entity DROP COLUMN ptet_elected;
ALTER TABLE entity DROP COLUMN sstb;
ALTER TABLE entity DROP COLUMN state;
ALTER TABLE entity DROP CONSTRAINT entity_return_form_check;
ALTER TABLE entity ADD CONSTRAINT entity_return_form_check
  CHECK (return_form IN ('1120-S','1065','1120'));
"""
    )
