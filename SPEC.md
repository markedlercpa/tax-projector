# Tax Planning Platform Engineering Spec

Dec 17, 2026 · @Mark Edler

## Summary

Build an internal web app that takes a client group from raw data to a reviewed, client-ready tax plan PDF in six gated modules, replacing the TAX-PLN Excel workpaper templates (PLN-1, PLN-1A).

**Goals**

- One system of record for each tax plan: sources, projections, book-to-tax adjustments, strategies, review and deliverable
- Import prior-year returns, QBO books via API and other financials without retyping
- Project current-year results with manual overrides that carry a reason and a source
- Calculate every business return type, every Form 1040 scenario and Form 1041, across multi-entity structures with K-1 flow-through
- Enforce the firm gates: PY tie-out before projection is final, manager sign-off before delivery
- Microsoft Entra single sign-on with role-based access

**Non-goals (v1)**

- Filing or e-filing returns (CCH stays the preparation system)
- Client-facing portal or client logins
- International forms (5471, 8865, 8858) beyond flagging for partner escalation
- Gift and estate projections (709, 706) beyond flagging
- Replacing Karbon for work management or Ignition for engagement letters

**Success metrics**

| Metric | Target |
| --- | --- |
| Plan cycle time, kickoff to delivered PDF | Cut 50% vs Excel baseline |
| Manual keying of PY return and TB data | 0 lines for QBO and CCH-sourced clients |
| Plans delivered without manager sign-off | 0 (system-enforced) |
| Calc engine variance vs filed PY return on test set | Within $1 per line |
| Checks tab open items at delivery | 0, or plan labeled Draft |

## Users, roles and access

Access is granted only through Microsoft Entra ID (the Edler Zain tenant); roles are Entra app roles mapped to security groups, never assigned per user in the app.

**Authentication**

- OIDC authorization code flow with PKCE via MSAL; single tenant; no local passwords
- MFA and Conditional Access enforced by Entra policy, not the app
- Access token carries `roles` claim; API validates issuer, audience, signature and role on every request
- Session: 8-hour idle timeout, refresh via MSAL silent token
- Offboarding: disabling the Entra account revokes access at next token refresh (max 60 min)

**Roles**

| Role | Entra group | Purpose |
| --- | --- | --- |
| Admin | EZ-TaxPlan-Admin | Users, integrations, rate tables, templates, strategy library |
| Partner | EZ-TaxPlan-Partner | Final approval, escalations, release to client |
| Manager | EZ-TaxPlan-Manager | Review, sign-off, assign plans |
| Preparer | EZ-TaxPlan-Preparer | Ingestion, prep, projections, recommendations |
| Viewer | EZ-TaxPlan-Viewer | Read-only (sales, CAS, client service) |

**Permission matrix**

| Action | Admin | Partner | Manager | Preparer | Viewer |
| --- | --- | --- | --- | --- | --- |
| Create client group and plan | Yes | Yes | Yes | No | No |
| Import data, edit projections and M-1s | No | Yes | Yes | Yes (assigned plans) | No |
| Add or clear review notes | No | Yes | Yes | Respond only | No |
| Manager sign-off | No | Yes | Yes (not own prep) | No | No |
| Partner approval and release PDF | No | Yes | No | No | No |
| Reopen a signed-off plan | No | Yes | No | No | No |
| Edit rate tables and strategy library | Yes | Yes | No | No | No |
| View any plan | Yes | Yes | Yes | Assigned only | Yes |
| Manage QBO and integration connections | Yes | No | No | No | No |

**Rules**

- Segregation of duties: preparer and manager sign-off cannot be the same user on one plan
- Plan-level assignment (preparer, manager, partner) controls write access within a role
- Escalation flags (international, gift and estate, controversy, opinion letters) route to the partner role and block release until cleared

## Tenancy and client isolation

Each client group is its own tenant (client workspace): data, documents, QBO connections and staff access are scoped to that tenant, and no query can cross tenants.

**Tenant model**

| Level | Maps to | Holds |
| --- | --- | --- |
| Firm | Edler Zain Entra tenant | Users, roles, rate tables, strategy library, templates |
| Tenant (client workspace) | Ignition client group | Entities, owners, trusts, plans, documents, QBO connections |
| Plan | Tax year engagement | Imports, projections, M-1s, scenarios, review, deliverables |

**Isolation controls**

- Every tenant-owned table carries `tenant_id`; PostgreSQL row-level security policies enforce it, set per request from the session (`SET app.tenant_id`)
- API resolves tenant from the route (`/t/{tenant_id}/...`) and checks the user’s tenant membership before any data call
- Documents: one Azure Blob container per tenant; access by short-lived SAS issued by the API only
- Secrets: QBO tokens in Azure Key Vault, one secret per tenant, entity and realm; the app identity reads them, users never see them
- Encryption: per-tenant data key (envelope encryption) for document blobs and token secrets
- Search, exports and reports are tenant-scoped; firm-wide views (pipeline, workload) show metadata only, no financials
- Automated test in CI: every endpoint called with a foreign `tenant_id` must return 404

**Tenant membership**

- Firm role sets what a user can do; tenant membership sets where
- Partner and Admin: all tenants by default; Manager, Preparer, Viewer: only tenants they are assigned to
- Membership granted at provisioning and changed by Manager or Partner; every change is audited

**Provisioning flow**

1. Manager or Partner selects the Ignition client group (signed engagement letter required) or Karbon client
2. System creates the tenant: `tenant_id`, RLS scope, blob container, Key Vault secret path, data key
3. Links the SharePoint client folder (client folder protocol) and the Karbon organization and contacts
4. Assigns the engagement team (partner, manager, preparers)
5. Loads the entity census from the engagement letter; adds owners, spouses and trusts
6. Opens QBO connection tasks for every entity with QBO books (below)
7. Tenant status moves Provisioning → Active when the team is assigned and every entity has a books source or an open item

**Deprovisioning**

- Archive: read-only, connections revoked, data retained per firm record-retention policy
- Purge: Partner-only, after the retention period; deletes rows, blobs, keys and secrets; writes a purge certificate to the audit log

## QBO authorization per client

Every QBO company (realm) is authorized separately and stored against its tenant and entity; one client’s token can never read another client’s books.

**Connection methods**

| Method | When | Who consents |
| --- | --- | --- |
| Accountant connection | Client books are already under the firm’s QBO Accountant account | Firm staff user with access to that client in QBOA |
| Client invite link | Firm has no QBOA access to the company | Client owner or admin, via an emailed, single-use, 7-day link |

**OAuth design**

- One Intuit developer app owned by the firm; OAuth 2.0 authorization code flow; scope `com.intuit.quickbooks.accounting`
- `state` parameter binds the callback to tenant, entity and requesting user; callback rejects any mismatch
- On callback: store `realm_id`, refresh token and token expiry in Key Vault; store company name and connection status in the app database
- App use is read-only: no write endpoints to QBO are built
- Access tokens (about 1 hour) are minted on demand and held in memory only
- Refresh tokens rotate on use; the newest token is always written back to Key Vault in the same transaction
- Nightly job refreshes every active connection and flags any that fail
- One realm maps to one entity; a realm already connected to another tenant is blocked and flagged to Admin

**Connection states**

| State | Meaning | Action |
| --- | --- | --- |
| Pending | Invite sent or consent not finished | Reminder at day 2 and day 5 |
| Connected | Token valid, last sync succeeded | None |
| Needs reauth | Refresh failed or consent revoked | Task to the plan preparer; client re-sent the invite link |
| Disconnected | Tenant archived or user disconnected | Token revoked at Intuit and deleted from Key Vault |

**Controls**

- Disconnect button per entity calls Intuit revoke and deletes the secret
- Every sync logs realm, user or job, endpoints called and row counts
- Connection list per tenant shows company name, realm, connected by, connected on, last sync

## Architecture

One Azure deployment in the firm subscription serves all tenants; the API enforces tenant scope and the database enforces it again with row-level security.

*Diagram: Every request is tenant-scoped from browser to data store (system architecture · Azure, single firm deployment, tenant-isolated)*

The browser talks only to the web app and API; tokens, documents and books data never leave the firm subscription except to the named integrations.

**Stack**

| Layer | Choice | Reason |
| --- | --- | --- |
| Frontend | React, TypeScript, Next.js, AG Grid, MSAL React | Spreadsheet-grade grids for TBs and projections |
| API | Python 3.12, FastAPI, Pydantic | Same language as the tax engine; typed contracts |
| Tax engine | Python package, pure functions, `Decimal` math, versioned by tax year | Testable line by line; no float rounding |
| Jobs | Azure Container Apps jobs, Azure Service Bus | Imports, OCR, QBO sync and PDF run off the request path |
| Database | Azure Database for PostgreSQL Flexible Server | Row-level security, JSONB for return line data |
| Documents | Azure Blob Storage, one container per tenant | Isolation and per-tenant keys |
| Secrets | Azure Key Vault | QBO tokens, data keys, integration keys |
| OCR | Azure AI Document Intelligence, custom models per form | Prior-year return extraction |
| PDF | HTML templates rendered by headless Chromium (Playwright) | Brand control, same template for preview and final |
| Hosting | Azure Container Apps, Front Door with WAF, private endpoints | No public database or storage endpoints |
| Observability | Application Insights, Log Analytics | Traces per tenant and plan |
| CI/CD | GitHub Actions, Bicep infrastructure as code | Repeatable environments |

**Decisions**

- Logical multi-tenancy (shared database, RLS) over database-per-tenant: one schema to migrate, isolation tested in CI
- Tax engine is a separate package with no I/O: it takes a plan snapshot and returns results, so any result can be reproduced from its snapshot
- Environments: dev, staging, prod; dev and staging use synthetic clients only, never client data

## Data model

Every financial number in a plan traces to a source row (import line, manual adjustment or rate table entry); totals are always computed, never stored as typed values.

**Core tables** (all tenant-owned tables carry `tenant_id`)

| Table | Key fields | Notes |
| --- | --- | --- |
| `tenant` | id, name, ignition\_client\_group\_id, karbon\_org\_id, sharepoint\_folder\_url, status | Client workspace |
| `tenant_member` | tenant\_id, user\_oid, plan\_role | Entra object id; audited |
| `entity` | id, legal\_name, ein, state, formation\_date, tax\_class, return\_form, fye\_month, accounting\_method, books\_source | Forms: 1120, 1120-S, 1065, Sch C, Sch E, Sch F, disregarded |
| `taxpayer` | id, type (individual, couple, trust, estate), filing\_status, resident\_state, dob, trust\_type | 1040 or 1041 filer |
| `ownership` | owner\_id, owned\_entity\_id, profit\_pct, loss\_pct, capital\_pct, effective\_from, effective\_to, source\_doc\_id | Owners can be taxpayers or entities (tiered) |
| `qbo_connection` | entity\_id, realm\_id, status, connected\_by, connected\_on, last\_sync\_at, secret\_ref | Token itself lives in Key Vault |
| `plan` | id, tax\_year, status, module\_status, preparer, manager, partner, ytd\_period\_end, basis | One per client group per year |
| `source_document` | id, kind, tax\_year, entity\_or\_taxpayer\_id, blob\_path, sharepoint\_url, karbon\_request\_id, status | Found, Requested, Missing |
| `import_batch` | id, plan\_id, source (qbo, return\_pdf, cch\_export, csv, xlsx), status, row\_count, hash | Immutable once committed |
| `tb_line` | batch\_id, entity\_id, as\_of, account\_id, debit, credit | Trial balance of record |
| `account` | entity\_id, source\_account\_id, name, type, tax\_category\_code | Mapped to the firm tax category chart |
| `return_line` | batch\_id, form, schedule, line\_code, value, entity\_or\_taxpayer\_id | Normalized PY return data |
| `projection_line` | plan\_id, entity\_id, tax\_category\_code, ytd\_actual, remaining\_method, remaining\_amount, fy\_projection | Computed |
| `manual_adjustment` | plan\_id, target, amount, reason, source\_doc\_id, created\_by | Required reason |
| `book_tax_item` | plan\_id, entity\_id, m1\_line, kind (permanent, temporary), amount, authority, reversal\_year | M-1 and M-3 |
| `carryover` | taxpayer\_or\_entity\_id, kind, year\_generated, amount, used | NOL, capital loss, passive, charitable, credit, 179 |
| `basis_ledger` | owner\_id, entity\_id, year, opening, income, contributions, distributions, losses, debt\_basis, closing | Sec. 705, 1366, 1367; Form 7203 |
| `scenario` | plan\_id, name, is\_baseline, snapshot\_hash | Baseline plus alternatives |
| `strategy_applied` | scenario\_id, strategy\_id, inputs, savings\_federal, savings\_state | Links to library |
| `review_note` | plan\_id, anchor, author, status, response | Open, Responded, Cleared |
| `signoff` | plan\_id, module, role, user\_oid, at, snapshot\_hash | Locks the snapshot |
| `deliverable` | plan\_id, version, pdf\_blob\_path, sharepoint\_url, released\_by, released\_at | Versioned |
| `open_item` | plan\_id, category (Missing, Assumption, Conflict, Estimate), cell\_ref, responsible, karbon\_status | Mirrors the workpaper Open Items tab |
| `audit_event` | tenant\_id, user\_oid, action, object, before, after, at | Append-only |

**Firm-level tables** (no `tenant_id`)

| Table | Purpose |
| --- | --- |
| `tax_rate_table` | Every rate, bracket, limit and phase-out by year and jurisdiction, with authority and verified date |
| `tax_category` | Firm tax category chart that every account maps to |
| `strategy` | Strategy library: eligibility rules, inputs, calc reference, authority, client-facing text |
| `pdf_template` | Versioned deliverable templates |
| `app_user` | Entra object id, display name, firm role (synced from Entra) |

## Plan workflow

Each plan moves through six modules in order; a module opens only when the one before it is marked complete, and two gates are enforced by the system.

*Diagram: A plan moves through six modules and two hard gates (plan workflow · 6 modules, 2 gates)*

A PY tie-out break holds the plan in Draft; only a cleared manager and partner sign-off unlocks the PDF release.

## Module 1: Ingestion

Ingestion loads every source into an immutable import batch; nothing reaches a projection until its batch is mapped and balanced.

**Sources**

| Source | Method | Output | Validation |
| --- | --- | --- | --- |
| Prior-year returns (filed PDF) | Azure Document Intelligence custom models: 1040 and schedules, 1120, 1120-S, 1065, 1041, K-1s, 4562, 7203, state returns | `return_line` rows with field confidence | Fields under 0.90 confidence queued for preparer verify; extracted totals recomputed from lines |
| CCH return export | CCH Axcess export file (format confirmed in discovery) | `return_line` rows, no OCR | Line count and key totals vs PDF |
| IRS transcripts | PDF parse of account, wage and income, and record of account transcripts | Estimates paid, withholding, W-2 and 1099 detail | Ties to client-reported payments |
| QBO (API) | TrialBalance at PY FYE, PY YTD end, CY YTD end; ProfitAndLoss by month; BalanceSheet; Account list (active and inactive); GeneralLedger detail for scan accounts | `tb_line`, `account` | Debits = credits; P&L net income = balance sheet CY earnings |
| Other ledgers | Excel or CSV upload against the firm TB template; Xero and Zoho Books API connectors in phase 2 | `tb_line`, `account` | Same as QBO; months covered recorded for annualization |
| Client financial statements | P&L and balance sheet upload | `tb_line` at statement date | Assets = liabilities + equity; differences go to a labeled line, never plugged |
| Payroll registers | Gusto, ADP or other CSV export | Wages, withholding and pay frequency by person and entity | Ties to payroll expense in the TB |
| No-books entities | Manual entry grid from bank statements and intercompany fees | `tb_line` flagged Estimate | Every line commented, Open Item created |
| Supporting documents | Upload or pull from SharePoint and Karbon client requests | `source_document` | Status Found, Requested, Missing |

**Account mapping**

- Every account maps to one firm `tax_category`; unmapped accounts block the batch from committing
- Suggested mapping from account type, name rules and the tenant’s prior-year mapping; preparer confirms
- Mapping is saved per tenant and entity and reused on every re-sync and next year’s plan

**Re-sync and versioning**

- A QBO re-pull or new upload creates a new batch; committed batches are never edited
- Diff view shows changed accounts and amounts between batches before the new one is adopted
- Adopting a batch reruns projections and flags any signed-off module as Changed after sign-off

**Document inventory**

- Required-document checklist per plan (PLN-1 Step 0): PY returns and K-1s, governing documents, current books, payroll, estimates and withholding, depreciation schedules, acquisition and loan documents, retirement plans, carryovers
- Each item links to its SharePoint file or Karbon request; anything not Found creates an Open Item

## Module 2: Planning prep

Prep confirms who and what is in scope and proves the books tie to the filed returns; the projection cannot be marked final until every tie-out line is Tied.

**Entity census**

- Every entity named in any source (engagement letter, PY returns, K-1s, governing documents, bank and payroll data, call notes) is listed, books or not
- Per entity: legal name, EIN, state, formation date, owners and percentages, tax classification, return form, FYE, method, books source, payroll provider
- Ownership conflicts between sources (operating agreement vs K-1 profit, loss, capital) are stored side by side; the operating agreement wins by default and a Conflict open item is created
- Structure chart is generated from `ownership`: taxpayers, trusts and entities, with disregarded entities shown inside their owner

**PY tie-out (gate)**

| Check | Compares | Pass |
| --- | --- | --- |
| Book net income | TB vs Schedule M-1 line 1 (or M-3) | Within $1 |
| Each M-1 item | Return vs books | Within $1 |
| Total assets | TB vs Schedule L | Within $1 |
| Ending equity | TB vs Schedule L and M-2 | Within $1 |
| Opening CY equity | PY ending equity per return after agreed AJEs | Within $1 |
| Direct entries to equity | All JEs posted to retained earnings or equity | Listed and explained |
| Unscheduled assets | BS assets missing from the return’s depreciation schedule | Listed |

- Status per line: Tied, Not tied, Return not received
- Breaks create Open Items with the dollar difference; there is no plug field anywhere in the app

**Owner facts**

- Wages by spouse and employer from payroll register or paystub; PY W-2 only as a flagged fallback
- Federal and state withholding and estimated payments; unknown stays $0 with an Open Item
- Carryovers from the PY return
- Retirement plans across the controlled or affiliated group (Sec. 414(b), (c), (m))
- Basis by owner and entity from PY K-1 capital and share of liabilities (Sec. 705, 752, 1366, 1367)
- Distributions per books by owner; non-pro-rata S corp distributions flagged
- Life events captured as structured flags: job change, acquisition, entity change, asset purchase, sale, move

**Completion criteria**

- Every entity has a books source or an Open Item
- Every required document is Found or has an Open Item with its Karbon request status
- PY tie-out count is 0, or the plan is labeled Draft and the reason shows on the Checks panel

## Module 3: Projections

The full-year projection per entity = YTD actual from the TB of record + remaining months by a chosen method + manual adjustments, each with a reason and source.

**Projection grid** (per entity, per tax category)

| Column | Source |
| --- | --- |
| PY actual per return | `return_line` |
| PY YTD actual | TB at PY YTD end |
| CY YTD actual | TB at CY YTD end |
| Remaining-months method | Preparer choice per line |
| Remaining amount | Computed |
| Manual adjustment | `manual_adjustment` |
| FY projection | Computed |
| Variance vs PY, $ and % | Computed; flagged over a firm threshold |

**Remaining-months methods**

| Method | Calculation |
| --- | --- |
| Annualize | CY YTD / months covered × remaining months (months from the source period, not the QBO date) |
| PY seasonality | CY YTD × (PY full year / PY YTD) − CY YTD |
| Run rate | Average of last N months × remaining months |
| Fixed | Typed amount per remaining month (payroll, rent, debt service) |
| Schedule | Known future events by month (asset purchase, bonus, sale closing) |
| Hold at PY | PY amount; always creates an Assumption open item |

**Manual adjustments**

- Any line can be overridden at line, month or total level
- Required: amount, reason, category (Assumption, Estimate, Known event), source document or “client stated” with date
- Every override shows a marker in the grid and a row on Open Items until a source document is attached
- Overrides survive re-syncs; a re-sync that moves the underlying YTD figure flags the override for review

**Owner-level projections**

- Wages: remaining pay periods from register frequency × current gross; bonuses as Schedule events
- Non-business income (interest, dividends, capital gains, rental, Social Security, pensions, IRA distributions): PY amount or typed projection with source
- Estimated payments: paid to date + scheduled remaining installments

**Grid behavior**

- Spreadsheet keyboard navigation, copy and paste from Excel, monthly drill-down to TB and GL detail
- Every number clickable to its source (import line, override or calculation trace)
- Export the grid to Excel with formulas for reviewers who want to work offline

## Book-to-tax adjustments

Every difference between book income and taxable income is a `book_tax_item` with an amount, a type, an authority and a reversal pattern; the engine starts from projected book income and applies them to reach taxable income.

**Item fields**

| Field | Values |
| --- | --- |
| Entity and year | Required |
| Return line | M-1 line or M-3 Part II or III line, by form |
| Type | Permanent or temporary |
| Direction | Increases or decreases taxable income |
| Amount | Computed (rule) or entered (with source) |
| Authority | Code section or regulation, required |
| Reversal | Year-by-year schedule for temporary items |
| Deferred tax flag | C corps: feeds the book tax provision summary |

**Standard item library** (auto-suggested from GL scans and the M-1 scan list)

| Item | Authority | Default rule |
| --- | --- | --- |
| Meals | Sec. 274(k), (n) | 50% of meals accounts not deductible |
| Entertainment | Sec. 274(a) | 100% not deductible |
| Personal expenses | Sec. 262 | Flagged for review, no default |
| Fines and penalties | Sec. 162(f) | 100% not deductible |
| Lobbying and political | Sec. 162(e) | 100% not deductible |
| Federal income tax | Sec. 275 | Added back |
| Officer life insurance | Sec. 264 | Premiums added back |
| Tax-exempt interest | Sec. 103 | Removed from income |
| Depreciation and amortization | Sec. 167, 168, 179, 197 | Book minus tax from the fixed asset module |
| Startup and organization costs | Sec. 195, 248, 709 | Deduct and amortize per election |
| Loan costs | Reg. 1.446-5 | Amortize over loan term |
| Charitable | Sec. 170 | C corp limit; pass-through separately stated |
| Related-party accruals | Sec. 267, 404(a)(5) | Deduct when paid |
| Bad debts | Sec. 166 | Reserve reversed; specific write-offs allowed |
| Prepaids | Reg. 1.263(a)-4(f) | 12-month rule test |
| Guaranteed payments | Sec. 707(c) | Separately stated on K-1 |
| Business interest | Sec. 163(j) | Limitation calc and carryforward |
| Accrual-to-cash or method differences | Sec. 446, 481 | Entered with source |

**Fixed asset and cost recovery sub-module**

- Asset register per entity imported from PY Form 4562 detail or the depreciation schedule; additions from GL scan
- Tax methods: MACRS (GDS, ADS), bonus under Sec. 168(k), Sec. 179 with business income limit, Sec. 197 over 180 months from acquisition month, nonresidential real property over 39 years, Sec. 280F vehicle limits
- Book depreciation from the TB; difference flows to the M-1 automatically
- Every asset checked against PY basis, life and months used

**Views**

- M-1 reconciliation per entity (book net income → taxable income), PY column tied to the filed return
- M-3 when total assets are $10M or more (flagged automatically)
- Temporary differences rollforward: opening, originating, reversing, closing
- Proposed year-end AJEs (cost recovery, equity reclasses) as balanced debit and credit rows, exportable for the CAS team to post in QBO

## Tax calculation engine

The engine computes every return in the client group in dependency order (lower-tier entities first, then upper tiers, then trusts, then individuals), so each K-1 flows into its owner’s return in the same run.

**Return coverage**

| Filer | Form | Engine scope |
| --- | --- | --- |
| C corporation | 1120 | Taxable income, 21% rate (Sec. 11), NOL (Sec. 172), 163(j), charitable limit, estimated tax, PY and CY M-1 or M-3 |
| S corporation | 1120-S | Ordinary income, separately stated items, K-1 by owner per share, AAA, built-in gains and passive investment income flags, reasonable compensation inputs |
| Partnership and multi-member LLC | 1065 | Ordinary income, guaranteed payments, special allocations by agreement, K-1 by partner, self-employment by partner type, Sec. 754 flag |
| Sole proprietor and SMLLC | Schedule C | Net profit, SE tax, home office, vehicle |
| Rental and royalty | Schedule E Part I | Per property, passive activity limits (Sec. 469), real estate professional flag |
| Farm | Schedule F | Net farm profit, SE tax |
| Individual | 1040 | All filing statuses; wages; K-1s; investment income; retirement income; Schedule A (SALT cap and phase-down, charitable floor and limits); QBI (Sec. 199A, Form 8995-A); brackets; capital gains rates; AMT; SE tax with wage-base reduction; Additional Medicare; NIIT; credits; required annual payment (Sec. 6654); underpayment estimate |
| Trust and estate | 1041 | Grantor (flows to grantor 1040), simple and complex: DNI, distribution deduction, K-1 to beneficiaries, compressed brackets, NIIT, estimated tax |
| State | Resident and nonresident returns, PTE elective tax | Apportionment inputs, credits for taxes paid to other states, PTE election modeling by state |

**1040 scenarios covered in v1**

- Single, MFJ, MFS, HOH, qualifying surviving spouse; MFJ vs MFS comparison on demand
- Dependents and child-related credits; education credits
- Part-year and multi-state residency
- W-2 plus K-1 owners, multi-K-1 owners, passive and nonpassive activities with suspended losses
- Sale of business or interest: capital gain, Sec. 1231, depreciation recapture, installment sale, QSBS flag (Sec. 1202)
- Retirement: RMDs, Roth conversions, Social Security taxability
- Equity compensation: ISO and NSO exercise inputs, AMT effect
- Excluded in v1 (flag and escalate): expatriation, foreign earned income, foreign trusts, PFICs

**Multi-entity rules**

- Execution order from the ownership graph (topological sort); circular ownership is rejected with an error naming the loop
- Disregarded entities roll into their owner’s return; shown on the structure chart
- Intercompany balances match both sides; eliminations labeled pending review
- Consolidated views combine only entities with the same FYE and method
- Fiscal-year entities: K-1 lands in the owner’s year in which the entity’s year ends (Sec. 706(a))

**Basis and limitations**

- Basis ledger per owner and entity runs before losses reach the 1040: stock and debt basis (S corp, Form 7203), outside basis with Sec. 752 liabilities (partnership)
- Loss limits applied in order: basis, at-risk (Sec. 465), passive (Sec. 469), excess business loss (Sec. 461(l))
- Suspended amounts carried to the `carryover` table

**Engine rules**

- Pure functions; input = a plan snapshot, output = results plus a calculation trace per line
- Every rate, bracket, limit and phase-out read from `tax_rate_table` by year and jurisdiction; no rate typed in code
- Rate tables updated each year by Admin from IRS releases (Rev. Proc. inflation adjustments) and state releases; each row stores its authority and verified date
- Independent check: brackets and SE tax recomputed by a second simple routine; any difference over $1 shows on Checks
- PY column: engine re-computes the PY return from imported inputs; variance vs filed return over $1 per line shows on Checks

## Module 4: Planning recommendations

Recommendations are scenarios built on the locked baseline: each strategy changes defined inputs, the engine reruns the whole client group, and savings are the difference from baseline by taxpayer, entity and jurisdiction.

**Strategy library** (firm-level, maintained by Admin and Partner)

| Field | Purpose |
| --- | --- |
| Name and topic | Entity structure, owner compensation, retirement, cost recovery, state PTE, charitable, income timing, estimated tax, sale planning |
| Eligibility rules | Conditions on plan data (e.g. S corp with owner W-2, state with PTE regime, assets placed in service) |
| Inputs | Fields the preparer sets (amount, timing, entity, owner) |
| Engine changes | Which inputs, M-1s or elections it modifies |
| Authority | Code section, regulation, ruling, case |
| Facts it depends on | Shown to the reviewer and client |
| Risks and requirements | Documentation, deadlines, cash needed |
| Client-facing text | Plain-language explanation for the PDF |

**Starter strategies (v1)**

- S election or entity change; reasonable compensation and W-2 vs distribution mix
- State PTE elective tax by state
- Retirement: 401(k) employer contribution, SEP, cash balance plan sizing, controlled-group check (Sec. 414)
- Cost recovery: Sec. 179, bonus depreciation, cost segregation, vehicle (Sec. 280F)
- Timing: accelerate expenses, defer income, prepaids under the 12-month rule (cash method)
- Charitable: bunching, donor-advised fund, appreciated stock
- Hiring family members, accountable plan, augusta rule (Sec. 280A(g)), health insurance for S corp owners
- QBI optimization (wages and UBIA), QSBS eligibility review, installment sale
- Estimated tax safe harbor and Q4 payment plan

**Scenario workflow**

1. Baseline snapshot locks when Module 3 is complete
2. Eligibility engine lists strategies the facts support, ranked by estimated savings
3. Preparer adds strategies to one or more scenarios, sets inputs, adds facts and open questions
4. Engine reruns; comparison shows baseline vs each scenario: tax by return, total federal and state, cash impact, required payments
5. Preparer marks each strategy Recommend, Consider, or Not recommended, with the reason

**Guardrails**

- A strategy without its authority and facts cannot be marked Recommend
- Savings are labeled estimates; no output states a guaranteed outcome
- Strategies touching international, gift and estate, controversy or opinion work require partner approval before they reach the PDF
- Multi-year view (3 years) for strategies with reversal or timing effects

## Module 5: Manager review

Review happens in the app, on the numbers: notes anchor to a specific cell, line, M-1 item or strategy, and sign-off locks a snapshot hash that the PDF must match.

**Review notes**

- Anchored to any object (grid cell, import line, M-1 item, strategy, open item); thread with responses
- States: Open → Responded → Cleared (only the note author or a partner clears)
- Preparer task list of open notes; Karbon task created per note batch (optional)

**Review panel (Checks)**

| Check | Blocks sign-off |
| --- | --- |
| PY tie-out lines not Tied | Yes (unless partner accepts Draft) |
| TB debits ≠ credits, or BS out of balance | Yes |
| Unmapped accounts | Yes |
| Entity in census without books source or open item | Yes |
| K-1 not flowing to an owner, or basis not rolled | Yes |
| Override without reason | Yes |
| Open review notes | Yes |
| Engine independent check variance over $1 | Yes |
| Open items (Missing, Assumption, Conflict, Estimate) | No; listed in the PDF appendix as client action items |
| Escalation flags uncleared | Yes, partner only |

**Sign-off sequence**

1. Preparer marks Ready for review
2. Manager clears notes and signs off (cannot be the preparer)
3. Partner approves when the plan has escalation flags or exceeds a firm savings threshold (set by Admin); otherwise manager sign-off is final
4. Sign-off stores user, role, time and snapshot hash

**After sign-off**

- Any data change (re-sync, override, strategy edit) marks the module Changed after sign-off and voids release until re-signed
- Reopen requires a partner and a reason; the prior snapshot and PDF stay in history
- Review diff: side-by-side of what changed since last sign-off

## Module 6: Client deliverable

The PDF renders only from a signed-off snapshot; its numbers come from that snapshot hash, so the delivered plan always matches what the reviewer approved.

**PDF contents**

| Section | Content |
| --- | --- |
| Cover | Client group, tax year, prepared date, firm name and North Bethesda address |
| Summary | Projected federal and state tax before and after recommendations, estimated savings, remaining payments due with dates |
| Structure | Generated ownership chart of taxpayers, trusts and entities |
| Projected results | Per entity and per taxpayer: income, taxable income, tax, K-1 flow |
| Recommendations | Each strategy marked Recommend or Consider: what it is, estimated savings, facts it depends on, authority, deadline, action owner |
| Estimated payments | Federal and state schedule to meet safe harbor |
| Client action items | Open items assigned to the client, with due dates |
| Assumptions and limitations | Facts relied on, estimates labeled, no guarantee of outcome |

**Rendering**

- HTML template per section, versioned in `pdf_template`; headless Chromium renders preview and final from the same template
- Brand: Archia headings, Plus Jakarta Sans body, firm colors; American spelling; no em dashes in template text
- Charts (tax by scenario, savings by strategy) rendered as SVG from the snapshot
- Draft watermark on every preview and on any plan not signed off

**Release**

1. Partner or authorized manager clicks Release
2. System verifies snapshot hash = signed-off hash and no blocking checks
3. PDF saved to the tenant blob and to SharePoint: client folder › \[Year\] Tax Plan, named “\[Client\] \[Year\] Tax Plan \[YYYY-MM-DD\].pdf”, via Graph
4. SharePoint browser-view link stored on the `deliverable` row and posted to the Karbon work item
5. Client email prepared as an Outlook draft for the engagement partner to review and send; the app never sends client email

**Versioning**

- Each release is a new version; prior versions stay retrievable and are marked Superseded

## Integrations, security and audit

The app reads from the firm’s systems of record and writes back only links, documents and tasks; client data is encrypted, tenant-scoped and audited end to end.

**Integrations**

| System | Direction | Use | Auth |
| --- | --- | --- | --- |
| QuickBooks Online | Read | TB, P&L, BS, COA, GL detail | Per-realm OAuth 2.0 (see QBO authorization) |
| SharePoint (Graph) | Read and write | Pull client documents; save PDF deliverables | Entra app, `Sites.Selected` on the client site |
| Outlook (Graph) | Write drafts only | Client delivery email draft | Delegated, sender’s own mailbox |
| Karbon | Read and write | Client requests and document status; tasks and notes on the work item | Karbon API key in Key Vault |
| Ignition | Read | Client groups, signed engagement letters, entities in scope | Ignition API key in Key Vault |
| Azure AI Document Intelligence | Send and read | Return OCR | Managed identity |
| CCH Axcess | Read (file import) | PY return export | File upload |

**Security**

- Entra SSO only; MFA by Conditional Access; no shared accounts
- TLS 1.2+ in transit; AES-256 at rest; per-tenant data keys in Key Vault
- Private endpoints for database, storage and Key Vault; WAF in front of the web app
- Managed identities between Azure services; no secrets in code or config
- SSNs and EINs encrypted at field level; SSNs masked in the UI except to Manager and Partner on reveal (reveal is audited)
- Document uploads virus-scanned before storage
- Backups: point-in-time restore 35 days; geo-redundant storage
- Aligns with the firm’s written information security plan (IRS Pub. 4557, FTC Safeguards Rule) and Sec. 7216 limits on use of return information

**Audit trail**

- Append-only `audit_event` for every create, change, delete, view of sensitive fields, export, sign-off, release, QBO connect and disconnect, and tenant membership change
- Stores user, tenant, object, before and after values, time, IP
- Per-plan activity log in the UI; firm-wide audit export for Admin
- Retention matches the firm record-retention policy

## Testing

The engine is accepted only when it reproduces filed prior-year returns within $1 per line on a golden set of real, anonymized client returns.

| Test | Scope | Pass criteria |
| --- | --- | --- |
| Golden returns | 30 anonymized PY returns across 1040, 1120, 1120-S, 1065, 1041 and multi-entity groups | Every line within $1 of the filed return |
| Rule unit tests | Each calc rule with IRS form-instruction examples | Exact match |
| Independent checks | Brackets, SE tax, basis rollforward recomputed separately | Within $1 |
| Tenant isolation | Every endpoint called with a foreign `tenant_id` and foreign realm | 404, no data returned |
| QBO integration | Intuit sandbox companies; token refresh, revoke, reauth paths | All states reachable and recovered |
| OCR accuracy | 50 PY return PDFs | 98% field accuracy after confidence routing |
| Tick and tie | Automated checks from the firm tick-tie standard on every plan | Checks panel at 0 before release |
| Role and sign-off | Every permission in the matrix, positive and negative | Matrix enforced |
| UAT | 5 live plans run in parallel with the Excel workpaper | Same tax result within $1; preparer time logged |

## Phasing

| Phase | Scope | Exit criteria |
| --- | --- | --- |
| 1. Foundation | Entra SSO and roles, tenancy and provisioning, QBO per-client auth, audit log | Isolation tests pass; 3 tenants provisioned with live QBO connections |
| 2. Core plan (MVP) | Ingestion (QBO, Excel TB, PDF 1040, 1120-S, 1065), prep and tie-out, projections, M-1 library, engine for 1120-S, 1065, Schedule C and E, 1040, review, PDF | Golden set passes for those forms; 5 UAT plans delivered |
| 3. Full coverage | 1120, 1041, M-3, multi-state and PTE, full fixed asset module, CCH import, Karbon and Ignition integration, strategy library expansion | Golden set passes for all forms |
| 4. Extensions | Xero and Zoho connectors, 3-year multi-year planning, analytics across tenants (metadata only) | Prioritized after phase 3 review |

## Open questions

- [ ] Build vs buy: compare against off-the-shelf planning tools before committing engineering spend (owner: Partner)
- [ ] Who builds and hosts: internal developer, contractor, or agency; which Azure subscription
- [ ] CCH Axcess export: which return export format is available to the firm
- [ ] Partner-approval savings threshold for Module 5
- [ ] Client consent text for the QBO invite link and Sec. 7216 use of return information
- [ ] Record-retention period for archived tenants
- [ ] Whether clients ever get a portal login (out of scope for v1)
- [ ] State coverage order for phase 3 (start with MD, PA, VA, DC, NY, NJ?)
