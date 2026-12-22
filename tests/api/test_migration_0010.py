"""Migration 0010 on data shaped the old way: one client record holding its entities.

Runs in its own database: upgrade to 0009, write a client with an entity, books, a QuickBooks
connection, an EIN and a close, upgrade to head, and check that the entity and its rows moved
to a linked company and the encrypted values still open.
"""

import dataclasses
import uuid
from typing import Any

import psycopg

from tests.api.conftest import ADMIN_URL, API, APP_PW, APP_ROLE

DB = "taxplan_mig_test"


def _url() -> str:
    base = psycopg.conninfo.conninfo_to_dict(ADMIN_URL)
    host, port = base.get("host", "localhost"), base.get("port", "5432")
    return f"postgresql://{APP_ROLE}:{APP_PW}@/{DB}?host={host}&port={port}"


def test_entities_move_to_linked_companies(database: str) -> None:
    from alembic import command
    from alembic.config import Config

    from app import config, crypto, db

    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB} OWNER {APP_ROLE}")
    saved = config.get_settings()
    config.set_settings(dataclasses.replace(saved, database_url=_url()))
    db.reset_engine()
    try:
        cfg = Config(str(API / "alembic.ini"))
        cfg.set_main_option("script_location", str(API / "migrations"))
        command.upgrade(cfg, "0009")

        fid, eid, tp = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        ein = crypto.encrypt(str(fid), "ein", "123456789")
        token = crypto.encrypt(str(fid), "qbo_refresh_token", "rt-secret")
        with psycopg.connect(_url()) as c:
            c.execute("select set_config('app.tenant_id', %s, false)", (str(fid),))
            c.execute("insert into tenant (id, name) values (%s, 'Old Client')", (fid,))
            c.execute(
                "insert into entity (id, tenant_id, legal_name, ein_enc, return_form, fye_month,"
                " books_source) values (%s, %s, 'Old Op Co', %s, '1120-S', 12, 'qbo')",
                (eid, fid, ein),
            )
            c.execute(
                "insert into taxpayer (id, tenant_id, display_name, type, filing_status)"
                " values (%s, %s, 'Old Owner', 'couple', 'mfj')",
                (tp, fid),
            )
            c.execute(
                "insert into ownership (tenant_id, owner_taxpayer_id, owned_entity_id, profit_pct)"
                " values (%s, %s, %s, 60)",
                (fid, tp, eid),
            )
            c.execute(
                "insert into account (tenant_id, entity_id, source_account_id, name)"
                " values (%s, %s, '1', 'Checking')",
                (fid, eid),
            )
            c.execute(
                "insert into qbo_connection (tenant_id, entity_id, realm_id, status, connected_by,"
                " refresh_token_enc) values (%s, %s, 'r1', 'connected', 'u', %s)",
                (fid, eid, token),
            )
            c.execute(
                "insert into close_period (id, tenant_id, entity_id, period_end)"
                " values (%s, %s, %s, '2026-11-30')",
                (cid := uuid.uuid4(), fid, eid),
            )
            c.execute(
                "insert into close_task (tenant_id, close_id, section, title)"
                " values (%s, %s, 'Cash', 'Reconcile')",
                (fid, cid),
            )
            c.execute(
                "insert into plan (tenant_id, tax_year, ytd_period_end)"
                " values (%s, 2026, '2026-11-30')",
                (fid,),
            )
        with psycopg.connect(_url()) as c:
            c.execute(
                "insert into qbo_realm_registry (realm_id, tenant_id, entity_id)"
                " values ('r1', %s, %s)",
                (fid, eid),
            )

        command.upgrade(cfg, "head")

        with psycopg.connect(_url()) as c:
            c.execute("select set_config('app.tenant_id', %s, false)", (str(fid),))
            link = c.execute(
                "select to_tenant_id, relation, inherit, pct from tenant_link"
                " where from_tenant_id = %s",
                (fid,),
            ).fetchall()
            assert len(link) == 1
            company, relation, inherit, pct = link[0]
            assert relation == "owner" and inherit and pct == 60
            # The family alone sees only its own rows: the entity moved.
            assert c.execute("select count(*) from entity").fetchone() == (0,)
            assert c.execute("select count(*) from plan").fetchone() == (1,)
            assert c.execute("select count(*) from taxpayer").fetchone() == (1,)
            ids = f"{fid},{company}"
            c.execute("select set_config('app.read_tenants', %s, false)", (ids,))
            row: Any = c.execute("select tenant_id, ein_enc from entity").fetchone()
            assert row[0] == company
            assert crypto.decrypt(str(company), "ein", row[1]) == "123456789"
            for table in ("account", "qbo_connection", "close_period", "close_task"):
                got = c.execute(f"select distinct tenant_id from {table}").fetchall()
                assert got == [(company,)], table
            tok: Any = c.execute("select refresh_token_enc from qbo_connection").fetchone()
            assert crypto.decrypt(str(company), "qbo_refresh_token", tok[0]) == "rt-secret"
            kind = c.execute("select kind from tenant where id = %s", (company,)).fetchone()
            assert kind == ("company",)
            reg = c.execute("select tenant_id from qbo_realm_registry").fetchone()
            assert reg == (company,)
    finally:
        config.set_settings(saved)
        db.reset_engine()
        with psycopg.connect(ADMIN_URL, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
