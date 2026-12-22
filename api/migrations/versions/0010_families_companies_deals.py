"""Families, companies and deals: record kinds, links, read and write scopes, data move.

Every family, company and deal is its own record (a tenant row) with its own team. A family
links to the companies it owns; a deal links to its target and its client parties. Row-level
security now compares tenant_id to two lists the API sets per request: the records a request
may read and the records it may write.

Existing data: each client becomes a family. Each of its entities moves to a new company
record, with everything that belongs to the entity (accounts, QuickBooks connection, fixed
assets, monthly books, closes, scorecard, cash and QofE settings). Plans, people, outside
owners and ownership stay with the family. Encrypted values bound to the old record id (EINs
and QuickBooks refresh tokens) are re-encrypted for the company.

Revision ID: 0010
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

# Rows that belong to an entity move with it (direct entity_id column).
ENTITY_TABLES = [
    "account",
    "qbo_connection",
    "fixed_asset",
    "fin_period",
    "fin_balance",
    "close_period",
    "fin_measurable",
    "fin_settings",
    "qofe_adjustment",
]
MOVE_TABLES = ["tenant", "entity", *ENTITY_TABLES, "close_task", "fin_measurable_value"]

FUNCS = """
CREATE OR REPLACE FUNCTION app_read_tenants() RETURNS uuid[] LANGUAGE sql STABLE AS $$
  SELECT CASE
    WHEN coalesce(current_setting('app.read_tenants', true), '') <> ''
      THEN string_to_array(current_setting('app.read_tenants', true), ',')::uuid[]
    WHEN app_tenant() IS NOT NULL THEN ARRAY[app_tenant()]
    ELSE '{}'::uuid[] END $$;
CREATE OR REPLACE FUNCTION app_write_tenants() RETURNS uuid[] LANGUAGE sql STABLE AS $$
  SELECT CASE
    WHEN coalesce(current_setting('app.write_tenants', true), '') <> ''
      THEN string_to_array(current_setting('app.write_tenants', true), ',')::uuid[]
    WHEN app_tenant() IS NOT NULL THEN ARRAY[app_tenant()]
    ELSE '{}'::uuid[] END $$;
CREATE OR REPLACE FUNCTION app_member_tenants() RETURNS SETOF uuid LANGUAGE sql STABLE AS $$
  SELECT tenant_id FROM tenant_member
  WHERE user_oid = app_user_oid() OR lower(email) = app_user_email() $$;
"""

SCHEMA = """
ALTER TABLE tenant ADD COLUMN kind text NOT NULL DEFAULT 'family'
  CHECK (kind IN ('family','company','deal'));
ALTER TABLE tenant ADD COLUMN parent_deal_id uuid REFERENCES tenant(id);
CREATE INDEX ix_tenant_kind ON tenant(kind);

CREATE TABLE tenant_link (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  from_tenant_id uuid NOT NULL REFERENCES tenant(id),
  to_tenant_id uuid NOT NULL REFERENCES tenant(id),
  relation text NOT NULL CHECK (relation IN ('owner','target','party')),
  role text NOT NULL DEFAULT '' CHECK (role IN ('','buyer','seller')),
  inherit boolean NOT NULL DEFAULT false,
  pct numeric(9,4),
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (from_tenant_id, to_tenant_id, relation),
  CHECK (from_tenant_id <> to_tenant_id)
);
CREATE INDEX ix_tenant_link_to ON tenant_link(to_tenant_id);
ALTER TABLE tenant_link ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_link FORCE ROW LEVEL SECURITY;
CREATE POLICY link_read ON tenant_link FOR SELECT USING (
  app_all_tenants()
  OR from_tenant_id = ANY(app_read_tenants())
  OR from_tenant_id IN (SELECT app_member_tenants())
  -- Seen from the other end only when it is an owner link: a deal's links stay with the deal.
  OR (relation = 'owner' AND (to_tenant_id = ANY(app_read_tenants())
                              OR to_tenant_id IN (SELECT app_member_tenants()))));
CREATE POLICY link_insert ON tenant_link FOR INSERT WITH CHECK (
  from_tenant_id = ANY(app_write_tenants()) AND to_tenant_id = ANY(app_write_tenants()));
CREATE POLICY link_update ON tenant_link FOR UPDATE
  USING (from_tenant_id = ANY(app_write_tenants()) AND to_tenant_id = ANY(app_write_tenants()))
  WITH CHECK (from_tenant_id = ANY(app_write_tenants())
              AND to_tenant_id = ANY(app_write_tenants()));
CREATE POLICY link_delete ON tenant_link FOR DELETE USING (
  from_tenant_id = ANY(app_write_tenants()) OR to_tenant_id = ANY(app_write_tenants()));
"""

POLICIES = """
DROP POLICY tenant_read ON tenant;
DROP POLICY tenant_write ON tenant;
DROP POLICY tenant_update ON tenant;
CREATE POLICY tenant_read ON tenant FOR SELECT USING (
  app_all_tenants()
  OR id = ANY(app_read_tenants())
  OR id IN (SELECT app_member_tenants())
  OR id IN (SELECT to_tenant_id FROM tenant_link
            WHERE inherit AND from_tenant_id IN (SELECT app_member_tenants()))
  OR id IN (SELECT from_tenant_id FROM tenant_link
            WHERE relation = 'owner' AND to_tenant_id = ANY(app_read_tenants())));
CREATE POLICY tenant_write ON tenant FOR INSERT WITH CHECK (id = ANY(app_write_tenants()));
CREATE POLICY tenant_update ON tenant FOR UPDATE USING (id = ANY(app_write_tenants()))
  WITH CHECK (id = ANY(app_write_tenants()));

DROP POLICY member_read ON tenant_member;
CREATE POLICY member_read ON tenant_member FOR SELECT USING (
  tenant_id = ANY(app_read_tenants()) OR user_oid = app_user_oid()
  OR lower(email) = app_user_email());

DROP POLICY audit_read ON audit_event;
DROP POLICY audit_insert ON audit_event;
CREATE POLICY audit_read ON audit_event FOR SELECT USING (
  tenant_id = ANY(app_read_tenants()) OR (tenant_id IS NULL AND app_tenant() IS NULL));
CREATE POLICY audit_insert ON audit_event FOR INSERT WITH CHECK (
  tenant_id = ANY(app_write_tenants()) OR tenant_id IS NULL);

DO $$
DECLARE r record; p record;
BEGIN
  FOR r IN
    SELECT c.relname FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity
      AND c.relname NOT IN ('tenant', 'tenant_member', 'audit_event', 'tenant_link')
      AND EXISTS (SELECT 1 FROM information_schema.columns col
                  WHERE col.table_schema = 'public' AND col.table_name = c.relname
                    AND col.column_name = 'tenant_id')
  LOOP
    FOR p IN SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = r.relname LOOP
      EXECUTE format('DROP POLICY %I ON %I', p.policyname, r.relname);
    END LOOP;
    EXECUTE format('CREATE POLICY %s_read ON %I FOR SELECT USING '
                   '(tenant_id = ANY(app_read_tenants()))', r.relname, r.relname);
    EXECUTE format('CREATE POLICY %s_insert ON %I FOR INSERT WITH CHECK '
                   '(tenant_id = ANY(app_write_tenants()))', r.relname, r.relname);
    EXECUTE format('CREATE POLICY %s_update ON %I FOR UPDATE USING '
                   '(tenant_id = ANY(app_write_tenants())) WITH CHECK '
                   '(tenant_id = ANY(app_write_tenants()))', r.relname, r.relname);
    EXECUTE format('CREATE POLICY %s_delete ON %I FOR DELETE USING '
                   '(tenant_id = ANY(app_write_tenants()))', r.relname, r.relname);
  END LOOP;
END $$;
"""


def _move_entities() -> None:
    """One company per existing entity, linked to its family, with its rows moved over."""
    bind = op.get_bind()
    for t in [*MOVE_TABLES, "tenant_link", "ownership"]:
        bind.execute(sa.text(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"))
    rows = bind.execute(
        sa.text(
            "SELECT e.id, e.tenant_id, e.legal_name, e.ein_enc, t.created_by "
            "FROM entity e JOIN tenant t ON t.id = e.tenant_id ORDER BY e.created_at"
        )
    ).all()
    if rows:
        from app import crypto  # needs TOKEN_ENC_KEY only when there is data to re-key

    for eid, fid, name, ein_enc, created_by in rows:
        cid = uuid.uuid4()
        bind.execute(
            sa.text(
                "INSERT INTO tenant (id, name, kind, created_by) VALUES (:id, :n, 'company', :c)"
            ),
            {"id": cid, "n": name, "c": created_by},
        )
        if ein_enc is not None:
            plain = crypto.decrypt(str(fid), "ein", ein_enc)
            bind.execute(
                sa.text("UPDATE entity SET ein_enc = :b WHERE id = :e"),
                {"b": crypto.encrypt(str(cid), "ein", plain), "e": eid},
            )
        bind.execute(
            sa.text("UPDATE entity SET tenant_id = :c WHERE id = :e"), {"c": cid, "e": eid}
        )
        for t in ENTITY_TABLES:
            bind.execute(
                sa.text(f"UPDATE {t} SET tenant_id = :c WHERE entity_id = :e"), {"c": cid, "e": eid}
            )
        bind.execute(
            sa.text(
                "UPDATE close_task SET tenant_id = :c WHERE close_id IN "
                "(SELECT id FROM close_period WHERE entity_id = :e)"
            ),
            {"c": cid, "e": eid},
        )
        bind.execute(
            sa.text(
                "UPDATE fin_measurable_value SET tenant_id = :c WHERE measurable_id IN "
                "(SELECT id FROM fin_measurable WHERE entity_id = :e)"
            ),
            {"c": cid, "e": eid},
        )
        bind.execute(
            sa.text("UPDATE qbo_realm_registry SET tenant_id = :c WHERE entity_id = :e"),
            {"c": cid, "e": eid},
        )
        conn = bind.execute(
            sa.text("SELECT id, refresh_token_enc FROM qbo_connection WHERE entity_id = :e"),
            {"e": eid},
        ).first()
        if conn is not None and conn[1] is not None:
            token = crypto.decrypt(str(fid), "qbo_refresh_token", conn[1])
            bind.execute(
                sa.text("UPDATE qbo_connection SET refresh_token_enc = :b WHERE id = :i"),
                {"b": crypto.encrypt(str(cid), "qbo_refresh_token", token), "i": conn[0]},
            )
        pct = bind.execute(
            sa.text(
                "SELECT coalesce(sum(profit_pct), 0) FROM ownership "
                "WHERE owned_entity_id = :e AND owner_taxpayer_id IS NOT NULL"
            ),
            {"e": eid},
        ).scalar()
        bind.execute(
            sa.text(
                "INSERT INTO tenant_link (from_tenant_id, to_tenant_id, relation, inherit, pct,"
                " created_by) VALUES (:f, :c, 'owner', true, :p, 'migration-0010')"
            ),
            {"f": fid, "c": cid, "p": pct},
        )
    for t in [*MOVE_TABLES, "tenant_link", "ownership"]:
        bind.execute(sa.text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))


def upgrade() -> None:
    op.execute(FUNCS)
    op.execute(SCHEMA)
    _move_entities()
    op.execute(POLICIES)


def downgrade() -> None:
    raise NotImplementedError("0010 moves data between records and cannot be reversed")
