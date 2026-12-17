# CLAUDE.md: Edler Zain Tax Planning Platform

Read `SPEC.md` before any work. It is the source of truth for scope, data model, modules and rules. This file sets the build rules for the prototype.

## Current goal

Build the prototype slice described in `KICKOFF.md` and deploy it to Render with `render.yaml`. Do not build beyond the slice without being asked.

## Stack

| Layer | Choice |
| --- | --- |
| Web | Next.js (App Router), TypeScript, React, AG Grid Community, MSAL React (`@azure/msal-browser`, `@azure/msal-react`) |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic |
| Tax engine | `engine/` Python package, pure functions, `decimal.Decimal` only, no I/O |
| Worker | Python process sharing the API codebase; jobs queued in Render Key Value (Redis protocol) via RQ |
| Database | Render Postgres |
| PDF | HTML templates (Jinja2) rendered with Playwright Chromium in the worker |
| Hosting | Render, defined in `render.yaml` (Blueprint) |

## Repo layout

```
/render.yaml          Render Blueprint
/SPEC.md              Engineering spec (do not edit without being asked)
/KICKOFF.md           Current build slice
/web                  Next.js app
/api                  FastAPI app, models, migrations, worker jobs
/api/app/...          routers, services, db, auth, qbo
/api/worker.py        RQ worker entry point
/engine               Tax engine package (installed into api with pip install -e ../engine)
/seed                 Synthetic clients and rate table seed CSVs
/tests                Engine golden tests and API tests
```

## Architecture rules

- One public origin: the browser talks only to the web service. Next.js rewrites `/api/*` to the API service over Render's private network (`API_INTERNAL_URL`). No CORS.
- Auth: MSAL in the browser (single tenant, Edler Zain Entra ID). The browser sends the Entra access token as a bearer token. The API validates issuer, audience, signature (JWKS) and expiry on every request, and reads the `roles` claim.
- Roles: Admin, Partner, Manager, Preparer, Viewer (SPEC.md, Users, roles and access). Enforce with a FastAPI dependency, never in the UI alone.
- No auth bypass in any deployed environment. A test-only fake token issuer may exist under `/tests` and must not be importable by the app.

## Tenancy rules (non-negotiable)

- Every tenant-owned table has `tenant_id` (UUID, not null, indexed).
- PostgreSQL row-level security is enabled and forced on every tenant-owned table. Policies compare `tenant_id` to `current_setting('app.tenant_id')`.
- The API sets `SET LOCAL app.tenant_id` inside each request transaction after checking tenant membership. The app's database role does not have `BYPASSRLS`.
- Routes are `/t/{tenant_id}/...`. A user who is not a member of the tenant gets 404, not 403.
- Write a test that calls every tenant route with a foreign `tenant_id` and asserts 404 and no data.

## QBO rules

- Intuit OAuth 2.0 authorization code flow, scope `com.intuit.quickbooks.accounting`, production environment. The app connects to live client QuickBooks companies.
- One connection per entity (realm). `state` is a signed, single-use value binding tenant, entity and user. Reject any mismatch on callback.
- Refresh tokens are encrypted before storage (AES-GCM, key derived from `TOKEN_ENC_KEY` with HKDF). Store the newest refresh token after every refresh, in the same transaction.
- Access tokens live in memory only.
- Read only. Never call a QBO write endpoint.
- A realm already connected to another tenant is blocked.

## Money and tax rules

- All money is `Decimal`, stored as `NUMERIC(18,2)`. Never use float for money or rates.
- No rate, bracket, limit or phase-out typed in code. Read them from `tax_rate_table` by tax year and jurisdiction.
- Do not invent tax rates. Seed `seed/tax_rates_2026.csv` with every row's `authority` filled and `verified` set to `false`. The UI shows a "Rates unverified" banner and the PDF shows a Draft watermark until a Partner marks the table verified.
- Every computed line returns a calculation trace (inputs, rule, authority).
- Totals are computed, never stored as typed values.
- No plug fields anywhere.

## Data rules

- The deployed app works with live client data from production QuickBooks companies.
- Live client data lives only in the production database. No real client data, names, SSNs or EINs in the repo, seeds, tests or logs; seeds and tests stay synthetic.
- SSN and EIN fields are encrypted at field level even with synthetic data.
- Never log tokens, secrets or full request bodies.

## UI and writing rules

- American spelling. No em dashes in any UI text, template or PDF.
- Plain labels: "Scope", "Projections", "Review", not sentence headlines.
- Firm name: Edler Zain. Address: 11200 Rockville Pike, Suite 250, North Bethesda, MD 20852. No tagline on the PDF.
- PDF fonts: Archia headings, Plus Jakarta Sans body (fall back to system sans if font files are not provided; leave a `TODO` for the font files).

## Quality bar

- Type hints everywhere in Python; `ruff` and `mypy` clean. TypeScript strict; `eslint` clean.
- Tests: `pytest` for engine and API; every engine rule has a unit test. Run tests before every commit.
- Small commits with clear messages. Push to `main` only when tests pass; Render auto-deploys from `main`.
- When something in `SPEC.md` is ambiguous, pick the simplest option that keeps the rules above, and list the decision in `DECISIONS.md`.

## Commands

```
# API
cd api && pip install -r requirements.txt && pip install -e ../engine
alembic upgrade head
uvicorn app.main:app --reload

# Worker
cd api && python worker.py

# Web
cd web && npm install && npm run dev

# Tests
pytest -q
```

## Environment variables

Set in Render (see `render.yaml`). Values marked `sync: false` are entered once in the Render dashboard.

| Name | Service | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | api, worker | Render Postgres connection |
| `REDIS_URL` | api, worker | Render Key Value for the job queue |
| `API_INTERNAL_URL` | web | Private host:port of the API |
| `NEXT_PUBLIC_ENTRA_TENANT_ID` | web | Entra tenant id |
| `NEXT_PUBLIC_ENTRA_CLIENT_ID` | web | Entra SPA app client id |
| `NEXT_PUBLIC_API_SCOPE` | web | `api://<api-app-id>/access_as_user` |
| `ENTRA_TENANT_ID` | api | Token validation |
| `ENTRA_API_AUDIENCE` | api | Expected `aud` |
| `INTUIT_CLIENT_ID`, `INTUIT_CLIENT_SECRET` | api, worker | Intuit production app (EZ Tax Planning) |
| `INTUIT_ENV` | api, worker | `production` |
| `INTUIT_REDIRECT_URI` | api | `https://ez-taxplan-api-4ea9.onrender.com/qbo/callback` |
| `TOKEN_ENC_KEY` | api, worker | Generated by Render; root key for token encryption |
| `STATE_SIGNING_KEY` | api | Generated by Render; signs OAuth `state` |
