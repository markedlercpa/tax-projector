# KICKOFF: Prototype Slice 1

## Setup checklist (Mark, before the first prompt)

| Step | Where | Output |
| --- | --- | --- |
| 1. Create private repo `ez-tax-plan` | GitHub | Empty repo |
| 2. Add `SPEC.md`, `CLAUDE.md`, `KICKOFF.md`, `render.yaml` to the repo root | GitHub | First commit |
| 3. Register SPA app "EZ Tax Plan Web (dev)"; redirect `https://ez-taxplan-web.onrender.com` (type SPA) | Entra admin center (needs admin) | Client id |
| 4. Register API app "EZ Tax Plan API (dev)"; expose scope `access_as_user`; add app roles Admin, Partner, Manager, Preparer, Viewer; grant the SPA app access to the scope | Entra admin center | API audience, scope |
| 5. Assign yourself the Partner role on the API app | Entra, Enterprise applications | Role claim in your token |
| 6. Create Intuit developer app with a sandbox company; redirect `https://ez-taxplan-web.onrender.com/api/qbo/callback` | developer.intuit.com | Client id and secret |
| 7. Connect GitHub to Render; New > Blueprint > pick the repo | Render, Edler Zain workspace | Services created, waiting on env vars |
| 8. Enter the `sync: false` values (Entra ids, Intuit keys, redirect URI) | Render dashboard | Services deploy |

If the Render URL differs from `ez-taxplan-web.onrender.com`, update the Entra and Intuit redirects to match.

## Prompt to paste into Claude Code

```
Read SPEC.md, CLAUDE.md and this KICKOFF.md. Build Prototype Slice 1 below, following every rule in CLAUDE.md. Work in small, tested commits and push to main when tests pass so Render deploys. Do not build anything outside the slice. Record judgment calls in DECISIONS.md. When done, give me the Render URL, what works, what is stubbed, and anything I need to set up.
```

## Slice 1 scope

Goal: in Chrome, sign in with Microsoft, create a client workspace, connect a QBO sandbox company, pull its trial balance, see a projection grid, run a simple S corp to 1040 calculation, and download a Draft PDF.

### 1. Foundation
- Repo layout per CLAUDE.md; `render.yaml` deploys web, api, worker, key value, Postgres
- `/healthz` on the API
- MSAL sign-in and sign-out; API validates Entra tokens and roles
- Firm role enforcement per the permission matrix in SPEC.md
- `audit_event` written for every create, change, delete, connect and disconnect

### 2. Tenancy
- Tables: `tenant`, `tenant_member`, `entity`, `taxpayer`, `ownership`, `qbo_connection`, `plan`, `import_batch`, `tb_line`, `account`, `projection_line`, `manual_adjustment`, `book_tax_item`, `tax_rate_table`, `tax_category`, `audit_event`
- RLS enabled and forced on all tenant tables; request-scoped `SET LOCAL app.tenant_id`
- Screens: Client workspaces list (only tenants the user belongs to), Create workspace (name only for now; Ignition link is a text field), Team (add members by email and plan role)
- Foreign-tenant test suite (404 on every route)

### 3. QBO connection
- Entity screen: add entity (legal name, return form 1120-S, FYE month, books source QBO)
- "Connect QuickBooks" button runs the OAuth flow; callback stores the encrypted refresh token on that entity
- Connection list shows company name, realm, connected by, connected on, last sync, status
- "Disconnect" revokes at Intuit and deletes the token
- Nightly refresh job in the worker (also runnable on demand)

### 4. Ingestion
- "Pull books" queues a worker job: Account list (active and inactive), TrialBalance at PY FYE, PY YTD end, CY YTD end
- Each pull creates an immutable `import_batch`; TB debits = credits check shown
- Mapping screen: map each account to a `tax_category` (seed a starter category list in `seed/`); unmapped accounts block commit

### 5. Projections
- Grid per entity by tax category: PY actual (from TB), PY YTD, CY YTD, method, remaining, override, FY projection
- Methods in Slice 1: Annualize, PY seasonality, Fixed, Hold at PY
- Override requires amount and reason; overridden cells marked

### 6. Engine (minimal)
- 1120-S: ordinary business income from FY projection plus M-1 items (meals 50% per Sec. 274(n), entertainment per Sec. 274(a)); K-1 to one owner at 100%
- 1040 (MFJ): owner W-2 wages (typed input), K-1 ordinary income, standard deduction, QBI deduction (simplified, below threshold only, flagged as simplified), ordinary brackets, total federal tax
- All rates from `tax_rate_table` seeded with `verified = false`; banner shown
- Calculation trace viewable per line

### 7. Draft PDF
- Worker renders a 3 to 4 page PDF: cover, summary (projected federal tax), entity results, 1040 results
- Draft watermark on every page; download from the plan screen

### Seed data
- One synthetic client workspace "Sample Holdings Group" with one S corp "Sample Operating Co LLC" (QBO sandbox) and one MFJ couple; no real names or numbers

## Out of scope for Slice 1
- PDF return OCR, CCH import, Excel TB upload, payroll import
- Review notes and sign-off, strategy library, scenarios
- 1120, 1065, 1041, states, basis, fixed assets
- SharePoint, Karbon, Ignition, Outlook integrations

## Done when
- [ ] I can sign in at the Render URL in Chrome with my Microsoft account
- [ ] A user without membership cannot see the sample workspace
- [ ] QBO sandbox connects, pulls a TB that balances, and disconnects cleanly
- [ ] The projection grid recalculates when I change a method or override
- [ ] The 1040 total federal tax shows with a calculation trace
- [ ] A Draft PDF downloads
- [ ] `pytest` passes, including the foreign-tenant suite
