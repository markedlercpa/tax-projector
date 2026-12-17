# Edler Zain Tax Planning Platform (prototype)

Read `SPEC.md` (scope), `CLAUDE.md` (build rules), `KICKOFF.md` (current slice) and
`DECISIONS.md` (judgment calls).

| Path | What it is |
| --- | --- |
| `web/` | Next.js app: MSAL sign-in, workspaces, team, entities, QBO, mapping and projection grids, plan, PDF |
| `api/` | FastAPI app, Alembic migrations, RQ worker jobs, PDF template |
| `engine/` | Tax engine: pure functions, Decimal only, calculation trace |
| `seed/` | Tax categories and the 2026 rate table (unverified) |
| `tests/` | Engine rule tests and API tests (Postgres, RLS, foreign-tenant sweep) |

## Run tests

Needs a Postgres 16 server you can connect to as a superuser (the suite creates its own
non-superuser role and database so RLS applies).

```bash
pip install -r api/requirements-dev.txt && pip install -e engine
TEST_PG_ADMIN_URL=postgresql://postgres:postgres@localhost:5432/postgres pytest
ruff check api engine tests && mypy api/app engine/ez_engine
cd web && npm ci && npm run lint && npm run typecheck
```

## Render

`render.yaml` deploys web, api, worker, Key Value and Postgres. The API pre-deploy step runs
migrations and `python -m app.seed`. Enter the `sync: false` values in the Render dashboard.
If the worker cannot start Chromium on the native runtime, move the worker to a Docker
runtime based on `mcr.microsoft.com/playwright/python`.
