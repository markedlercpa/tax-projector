# Decisions (Prototype Slice 1)

Judgment calls made where SPEC.md, CLAUDE.md or KICKOFF.md were silent or conflicted. Each
picks the simplest option that keeps the rules in CLAUDE.md.

## Access and roles

1. **QBO connections need the Admin role.** The SPEC permission matrix gives "Manage QBO and
   integration connections" to Admin only, and "Import data" to Partner, Manager and Preparer.
   KICKOFF step 5 assigns only Partner. To run the full slice, a user needs both Admin and
   Partner (roles are additive). The matrix is enforced as written.
2. **Partner and Admin see every workspace** (SPEC Tenant membership). Manager, Preparer and
   Viewer see only workspaces where they are on the team.
3. **Team members are added by email.** The membership binds to the Entra object id (`oid`)
   the first time that user signs in. Email comes from `preferred_username` (v2) or `upn` (v1).
4. **Preparer write access** requires a team role of preparer, manager or partner on that
   workspace ("assigned plans"). Slice 1 has no per-plan assignment yet.
5. **Only a Partner can mark a rate table verified.** The matrix lets Admin edit rate tables,
   but KICKOFF says "until a Partner marks the table verified".
6. **Tokens:** v1 and v2 Entra issuers are both accepted. The audience accepts the configured
   `ENTRA_API_AUDIENCE` and, when it is an `api://<guid>` URI, the bare GUID.

## Tenancy and data

7. **RLS on `tenant` and `tenant_member`.** Listing a user's workspaces crosses tenants, so the
   session also carries `app.user_oid`, `app.user_email` and `app.all_tenants` (set only for
   Admin and Partner). Policies use these; everything else compares `tenant_id` only.
8. **Settings apply to every transaction.** A session hook runs `set_config(..., true)` (the
   parameterized `SET LOCAL`) at the start of each transaction, so a commit mid-request
   cannot drop the tenant scope.
9. **Realm registry.** "A realm already connected to another tenant is blocked" cannot be
   checked under RLS, so a firm-level `qbo_realm_registry` table holds realm, tenant and entity
   ids only (no client data).
10. **Token storage:** Key Vault is out of scope on Render. Refresh tokens are AES-GCM
    encrypted in `qbo_connection.refresh_token_enc` with a per-tenant key derived by HKDF from
    `TOKEN_ENC_KEY`. EIN uses the same scheme. No SSN is collected in Slice 1.
11. **Audit trail** is append-only by design: no update or delete RLS policy exists, and a
    trigger refuses changes. Firm events (rate verification) carry a null `tenant_id`.
12. **PDFs are stored in Postgres** (`deliverable.pdf`), tenant scoped. Blob storage and
    SharePoint come later.
13. **Calc runs are stored** as snapshot plus results (`calc_run`) so the PDF renders from a
    fixed snapshot. Projection values themselves are computed on every read, never stored.
14. **`book_tax_item`** exists for entered M-1 items. The Slice 1 rule-based items (meals,
    entertainment) are computed by the engine and shown in the trace, not stored as rows.

## Ingestion and projections

15. **Plan fiscal year** is the entity year ending in the plan tax year (Sec. 706(a)). The YTD
    period end must be a month end and leave at least one remaining month.
16. **Three TB pulls per batch:** PY full year, PY start to PY YTD end, CY start to CY YTD end,
    each with `start_date` at the fiscal year start, basis from the plan (default Accrual).
17. **Suggested mappings** come from the QBO account type and name. They never count as mapped
    until a user accepts them ("Accept all suggestions" or per account).
18. **Commit is blocked** when any as-of date fails debits = credits, or any account in the
    batch is unmapped. Committed batches are never edited; a re-pull makes a new batch and the
    latest committed batch is the one projections use.
19. **Override = manual adjustment added to the FY projection** (SPEC Module 3: YTD +
    remaining + manual adjustments). Amount and reason are required; category defaults to
    Assumption. Overridden cells show a marker.
20. **Owner W-2 wages** are typed as a `manual_adjustment` with `target_kind = w2_wages` so they
    carry a reason and source like any other typed number.
21. **Synthetic seed batch.** The sample workspace has a committed `synthetic_seed` batch so
    the grid, calculation and PDF work before QBO is connected. Its numbers are invented and
    labeled synthetic.

## Engine

22. **2026 federal rates** were entered from Rev. Proc. 2025-32 and P.L. 119-21 with every row
    `verified = false`. A Partner must check each value against the source before relying on
    any result. Only MFJ and Single are seeded.
23. **1120-S:** every P&L category is treated as ordinary income in Slice 1; separately stated
    items are flagged as not split out.
24. **QBI (simplified):** 20% of K-1 ordinary income, limited to 20% of taxable income before
    QBI (no net capital gain in Slice 1). Above the threshold the deduction is not applied and
    a flag says so; SSTB, W-2 wage and UBIA limits come later.
25. **1040 tax** uses the rate schedule, not the tax tables, and excludes credits, AMT, NIIT
    and Additional Medicare (flagged). An independent bracket routine checks the result.

## Deployment

26. **Playwright on Render:** the native Python runtime cannot run `--with-deps` (no root), so
    the worker build runs `playwright install chromium` with `PLAYWRIGHT_BROWSERS_PATH=0` so
    the browser ships inside the virtualenv. If Chromium fails to start for a missing system
    library, switch the worker to a Docker runtime (see README).
27. **Nightly refresh** runs inside the worker: a scheduler thread enqueues `refresh_all` once
    per UTC day at `NIGHTLY_REFRESH_HOUR_UTC` (default 7), guarded by a Redis key. On demand:
    the Setup step "Refresh token now", or `python worker.py refresh-now`.
28. **Fonts and colors:** Archia, Plus Jakarta Sans and the firm color values are not in the
    repo. Templates fall back to system sans and neutral colors, marked TODO.
29. **File name** of the PDF download follows SPEC: "[Client] [Year] Tax Plan [YYYY-MM-DD].pdf".
    The Draft status shows as a watermark on every page, not in the file name.
30. **Production QuickBooks (12/17/26):** the app runs against the production Intuit app
    "EZ Tax Planning" (private app) with `INTUIT_ENV=production` and live client QBO data.
    Live data stays in the production database only; repo seeds and tests remain synthetic.

## UI rebuild

31. **Web UI styling:** the app uses Tailwind CSS, Radix dialog and tooltip primitives, Inter
    and a slate and indigo palette, per Mark's direction to use a typical SaaS look. This
    replaces item 28 for the web app only; the PDF templates still fall back as described.
32. **Guided plan workflow:** a plan has six steps (Setup, Books, Mapping, Projections, Tax
    results, Deliverable). `GET /t/{id}/plans/{plan}/status` computes each step's state from
    the database, and every step after the first incomplete one is locked (SPEC gate rule).
    The web app reads only this endpoint for progress, so the rules live in one place.
33. **Projections never block:** the step is complete once mapping is committed. Overrides
    are optional, so requiring one would block every plan without them.
34. **Stale results:** Tax results turn to "Inputs changed" when the current snapshot hash
    differs from the last run. The Deliverable step locks until the calculation is run again.
35. **Removing an ownership row** is a new `DELETE /ownership/{id}` (Create workspace
    permission, audited as `ownership.remove`) so a wrong share can be fixed without a
    database edit.
36. **Mapping after commit** is read-only in the UI. To change a mapping, pull the books again,
    which creates a new batch to map and commit.
37. **RLS guard:** `python -m app.seed` (the Render pre-deploy step) first checks that the
    database role is not a superuser and lacks BYPASSRLS. Such a role ignores every policy,
    even forced ones, so the deploy fails rather than ship an API without tenant isolation.
38. **npm audit:** one moderate finding remains in the copy of postcss bundled inside Next 15.
    The fix needs Next 16; it affects build-time CSS parsing of our own files only.
39. **QuickBooks redirect URI:** the callback sends the user back to `WEB_ORIGIN` (set in
    render.yaml), so either the web URI (`https://<web host>/api/qbo/callback`, proxied to
    the API) or the API URI works. Register exactly the value in `INTUIT_REDIRECT_URI` in the
    Intuit app.
40. **Rate table page:** `/rates/{year}` lists every seeded value with its authority. A Partner
    marks the table verified after a confirmation checkbox; the API records it in the audit
    log. The plan header's rates badge links there.

## Partnerships and C corporations (12/17/26, at Mark's request; KICKOFF had them out of scope)

41. **Return types:** an entity is Form 1120-S, 1065 or 1120, chosen when it is added and
    changeable on Setup (`PATCH /entities/{id}`, audited as `entity.update`). Migration 0002
    widens the database checks.
42. **Shared book-to-tax step:** every entity return starts from projected book income plus
    the M-1 meals (Sec. 274(n)) and entertainment (Sec. 274(a)) items.
43. **Form 1065:** ordinary business income per Sec. 702(a)(8) and 703(a). A new category,
    "Guaranteed payments to partners", is deducted in book income and reported per Sec.
    707(c). With no per-partner payment data yet, guaranteed payments are allocated by profit
    share (flagged).
44. **Partner self-employment:** every partner is treated as subject to SE tax on ordinary
    income plus guaranteed payments (K-1 box 14 code A). The limited partner exception of
    Sec. 1402(a)(13) is not applied (flagged). A per-partner status field comes later.
45. **Schedule SE on the 1040:** net earnings = SE earnings x 92.35% (Sec. 1402(a)(12)),
    nothing under $400 (Sec. 1402(b)(2)), 12.4% up to the wage base and 2.9% Medicare
    (Sec. 1401). Half is deducted for AGI (Sec. 164(f)). QBI excludes guaranteed payments
    (Sec. 199A(c)(4)(B)) and is reduced by the SE deduction attributable to the business
    (Reg. 1.199A-3(b)(1)(vi)). For single filers the wage base is reduced by W-2 wages; for
    joint filers it is not, because wages and SE income are not tracked per spouse (flagged).
    Additional Medicare (Sec. 1401(b)(2)) is still excluded.
46. **Form 1120:** taxable income = book income + M-1 items, floored at zero (NOL under Sec.
    172 flagged, not carried); tax at the Sec. 11(b) rate. Nothing flows to the 1040;
    dividends are not modeled (flagged). Corporate tax adds to the plan's projected federal
    tax, shown separately as `corporate_federal_tax`.
47. **New rate rows** (corporate rate, SE rates, net earnings factor, $400 minimum, 2026 wage
    base of $184,500, deductible share) are seeded unverified with authorities. Adding them
    makes the 2026 table unverified again until a Partner re-verifies it on `/rates/2026`.
48. **Books without QuickBooks:** each entity has a books source of QuickBooks, file import or
    manual entry, set when it is added and changeable on Setup. Import and manual entry post the
    same rows (account, optional QBO account type, debit and credit at the prior year end, prior
    year YTD end and current YTD end) to `POST /plans/{id}/entities/{id}/tb`. The result is an
    import batch in the `pulled` state, so the existing balance checks, mapping, commit gate and
    projections apply unchanged. Migration 0003 widens the source checks.
49. **Imported accounts are keyed by name** (case and spacing ignored), so a later upload reuses
    the same accounts and their mappings. Duplicate names in one upload are rejected. Account
    types must match a QuickBooks type or be blank; they drive the suggested tax category only.
50. **Files are parsed in the browser:** CSV or rows pasted from Excel, in a downloadable
    template with the period dates in the headers. Excel workbooks are not read directly (no
    server-side spreadsheet parser added); the screen says to save as CSV or paste. Loaded rows
    open in the manual grid for review, with live debit and credit totals, before saving.
    An unbalanced trial balance can be saved but cannot be committed.
51. Edit and delete are available for clients, team roles, entities, owners, ownership shares, plans, overrides and W-2 wages. Each change is audited with the before and after values or the counts removed.
52. Deleting an entity or plan removes everything under it (books, mappings, overrides, runs, deliverables). Entity and plan deletes require typing the name or tax year to confirm.
53. An entity connected to QuickBooks must be disconnected before it can be deleted, so a live token is never orphaned.
54. Committed books cannot be discarded; load new books instead. Uncommitted (pulled or failed) books can be discarded.
55. Changing plan dates or an entity year end does not rewrite existing books. Books whose dates no longer match the plan are ignored and the Books step asks for a fresh load.
56. Clients are archived, not deleted, to keep the audit trail. Archived clients are hidden by default on the home page.
57. **Full planning scope.** The engine now covers: Sec. 199A with W-2/UBIA limits, SSTB phase-in, loss netting and carryforward; Additional Medicare (Sec. 3101(b)(2)/1401(b)) and NIIT (Sec. 1411); the capital gain worksheet; Sec. 6654 safe harbor (90% current or 100%/110% prior) with a four-date schedule; MD, VA and DC individual tax with PTET credits; bonus depreciation, Sec. 179 and the Sec. 174A transition; basis, at-risk, passive and Sec. 461(l) limits; itemized deductions with the SALT cap phase-down and the Sec. 68 overall limit; HOH and MFS; SE health and HSA; Sec. 163(j); AMT; the Sec. 41 ASC credit and Sec. 24 CTC/ACTC; entity choice and QSBS. Each line carries its authority in the trace. All new rate rows are seeded unverified.
58. **Supersedes 45 and 46.** The SS wage base is now reduced by W-2 wages for every filing status (Sec. 1402(b)(1)), Additional Medicare is computed, Form 1120 carries the NOL (80% limit, Sec. 172(a)(2)) and dividends paid flow to owners as qualified dividends.
59. **Ownership webs.** An owner is a person or an entity. Entities compute in dependency order (owners after the entities they own) and K-1 items flow up tier by tier. A Disregarded entity needs one owner at 100%: owned by an entity it folds into that entity's books; owned by a person it becomes a Schedule C. Loops are rejected when the share is added and again at calculation. The designer is tenant-level, so every plan for the client uses one structure.
60. **Structure checks are warnings, not blocks,** except a loop or a Disregarded or Schedule C entity without one 100% owner, which stop the calculation (422). An S corporation with an entity owner is flagged under Sec. 1361(b)(1)(B), not rejected, because a disregarded owner is permitted.
61. **Planning inputs** are a fixed catalog (person, entity, owner-in-entity) stored per plan. Blank means zero. Percent inputs are entered as 0 to 100. An entity input limited to certain return forms is rejected for other forms.
62. **Simplifications flagged in the output:** the MD/VA PTET addition modification is not modeled; MD personal exemptions are not modeled; MD county tax uses the local rate entered (flagged when missing); the research credit limit omits the 25% test above $25,000 and the eligible small business AMT offset; Sec. 68 is measured on AGI less the rate threshold rather than taxable income; quarterly estimates assume even withholding (no annualized method).
63. **TY2025 placeholders:** the MD 2026 standard deduction and the DC unincorporated business tax rows use the latest published (TY2025) values; their authority says so. A Partner must confirm before verifying the 2026 table.
64. **QSBS** is informational: gross assets vs. the $75,000,000 limit, the $15,000,000 cap and the 50/75/100% holding-period tiers (Sec. 1202 as amended by P.L. 119-21), with the facts to confirm. No exclusion is applied to a projected gain. A zero tier under 3 years makes the table start at zero.
65. **Scenarios do not change the plan.** Reasonable compensation runs move officer pay between W-2 and K-1 for individual owners by share and add employer and employee FICA (wage base respected) to the payroll change. Entity choice reruns the same books as pass-through, S corp and C corp for this year only; sale and liquidation tax are not valued. The lowest-tax row is labeled, not recommended (Rev. Rul. 74-44; Watson).
66. **Plan assistant runs in our API, not on a hosted agent.** The API calls Claude (Opus 5.5, adaptive thinking, high effort) through the Anthropic Python SDK and runs the tool loop itself, so every tool call uses the asking user's tenant-scoped session, role checks and audit trail. Mark approved sending client plan data (names and amounts; never SSNs or EINs, which the tools never return) to Anthropic and adds ANTHROPIC_API_KEY on the API service himself. Without the key the panel says it is not set up.
67. **The assistant proposes; the user applies.** Read tools run at once. Write tools save a proposal with before and after values. Apply runs the same API function the screens use, inside a savepoint, and writes an `assistant.apply` audit entry next to the normal one. A failed apply is recorded on the proposal and nothing is changed. The assistant has no delete, EIN, team, QuickBooks or email tools. Proposals the user's role could not apply are refused at proposal time.
68. **One chat per plan and user,** stored with row-level security. Replies run as background work after the request and the panel polls, so long answers never hit the web proxy timeout. The next message tells the model which proposals were applied, rejected or failed. "New chat" removes the thread and any proposals still waiting.
69. **Refusal fallback is on:** requests use server-side fallbacks (`fallbacks: "default"`), so a safety decline is retried on a fallback model in the same call. A final refusal is shown in the chat and not saved to the history.
70. **Assistant guardrails in the prompt:** every answer is a draft for team review, tax positions cite authority and state the facts they depend on, no guaranteed outcomes, escalation topics go to Maher, pricing and scope go to Maher, Scott, Mark or Sami, and rates come only from the firm's rate table. Tool output drops calculation traces and is capped at 60,000 characters with a note. Logs hold token counts and request ids only, never message text.
71. **Outside owners.** An owner outside the plan (a corporation, individual, partnership, trust, tax-exempt organization, foreign person or other) is its own record, not a taxpayer, with a name, a type and a note. It needs no owner above it, cannot be owned, and can hold shares of client entities. The owned entity is computed in full; the outside owner's K-1 or dividend is shown and stops there. It never reaches a 1040, and outside owners get no return or estimates.
72. **S corporation checks for outside owners.** An outside corporation or partnership is an error under Sec. 1361(b)(1)(B) and Sec. 1362(d)(2); an outside foreign owner is an error under Sec. 1361(b)(1)(C). An outside trust, tax-exempt organization or other owner is a warning to confirm eligibility (Sec. 1361(c)(2), (d), (e) and (c)(6)). These are flags, not blocks, because the type is entered by the user and is not verified.
73. **PTET with outside owners.** For the MD/VA pass-through entity tax, an outside owner of type individual or trust counts toward the individual share; other outside types do not. This is a simplification of each state's member rules and is flagged for review.
74. **"Other owners (not modeled)"** fills an entity's unassigned percent up to 100% with one shared outside owner of type other. Running it again recalculates that share. A Disregarded entity owned by an outside owner is an error, because it is not part of the plan; give it a return form or remove it.
75. **One change tool for every planning section.** The assistant proposes through a single `propose_changes` tool holding an ordered list of changes. It covers structure (add and edit entities, people, outside owners and shares; remove shares and outside owners; fill Other owners), the plan's books-through date and basis, planning inputs, projection methods, overrides (add, edit, remove), books (enter a trial balance, map accounts, accept suggestions, commit or discard) and the calculation. A change that adds a record can be named with a ref so later changes in the same proposal use it. Apply runs every change in order, in one savepoint, through the same API functions the screens use; if any change fails, nothing is saved and the error is shown on the proposal. Proposals saved before this change still apply.
76. **Still left to the screens:** deleting entities, people and plans (they need a typed confirmation), EINs, team members, QuickBooks connect, disconnect and pull, and building the PDF.
77. **File attachments.** A user can attach PDFs, images (PNG, JPEG, GIF, WebP), Excel .xlsx, and CSV or text files, up to 10 MB each, 10 per message and 30 MB per chat. The type is read from the file's bytes, not its name. Excel is turned into CSV text per sheet on upload, because the model reads PDFs, images and text but not Excel; old .xls is refused. Files are stored in the database with row-level security, belong to one user's chat for one plan, can be downloaded from the chat, and are deleted with the chat or the plan. They are sent to Anthropic with the chat on each turn, with prompt caching so a file is not billed in full every time. Mark approved sending attached files; the panel says so and asks users not to type SSNs or EINs. File contents are never logged; uploads are audited by name and size.

## Fixed assets, basis and the multi-year projector (12/18/26, at Mark's request)

78. **MACRS by formula, not the Pub. 946 tables.** Depreciation is computed from the method (200DB, 150DB, SL), the switch to straight line and the convention (half-year, mid-quarter, mid-month), with the last year taking the remainder. Tests tie the 3, 5, 7, 15 and 39-year results to the Pub. 946 tables within $10 on $100,000. Intangibles amortize over 180 months from the month acquired (Sec. 197). Land is not depreciated. Assumes a calendar year, 100% business use and GDS; ADS, short years and listed property are not modeled and are flagged.
79. **Asset classes are seed rows,** like rates: recovery period, method, convention and eligibility for bonus and Sec. 179, each with its authority and verified=false until a reviewer checks them. The mid-quarter convention applies to a placed-in-service year when more than 40% of personal property basis is placed in the last quarter (Sec. 168(d)(3)).
80. **Bonus and Sec. 179.** Bonus uses the rate table percent for the year placed in service unless a percent is entered on the asset or the asset elects out (Sec. 168(k)(7)). Sec. 179 is limited by the dollar cap less the phase-out (Sec. 179(b)(1), (2)), cut pro rata across assets when over. The business income limit (Sec. 179(b)(3)) is not applied and is flagged. A year with no rate rows takes Sec. 179 as entered, flagged.
81. **The register replaces the depreciation inputs.** When an entity has assets, tax depreciation from the register replaces book depreciation in the calculation, and the old bonus, Sec. 179 and book depreciation inputs are ignored with a flag. An entity with no assets keeps the old inputs. The register belongs to the entity, so every plan for the client uses it.
82. **Dispositions.** A disposal year takes the disposal-year convention (none if placed in service and disposed the same year). Gain on personal property and intangibles is Sec. 1245 ordinary income up to depreciation taken; real property gain up to depreciation is unrecaptured Sec. 1250 gain (25% rate, flagged); the rest is Sec. 1231. A net Sec. 1231 loss is ordinary. Sec. 1231 lookback (Sec. 1231(c)) is not modeled and is flagged. Disposal gain is excluded from self-employment income (Sec. 1402(a)(3)).
83. **Basis order.** S corporation stock and debt basis follow Treas. Reg. 1.1367-1(f) and 1.1366-2: increases, then distributions (excess is capital gain, Sec. 1368(b)(2)), then nondeductible expenses, then losses against stock and then debt; losses over basis are suspended and carry forward. Partnerships follow Sec. 705 and 731 with the share of liability changes from the planning input (Sec. 752 allocation is not computed). Debt basis restoration (Sec. 1367(b)(2)(B)) is not modeled and is flagged. Basis is tested only for an owner with a beginning basis entered. C corporation stock basis is tracked for the exit only.
84. **Multi-year projection.** Future years use the latest rate table, grown by an optional index (default 0%, brackets held flat); rows marked not indexed in their authority, and fixed statutory amounts such as the QSBS exclusion percent, are not grown. Every projected row is unverified and labeled a planning assumption. Revenue grows income lines, expenses grow other lines, wages grow W-2 pay; depreciation comes from the register, not growth. One-time inputs (contributions, loans, carryforwards, Sec. 179 and bonus inputs, prior-year payments) are used in the plan year only. Prior-year tax and AGI, basis, suspended losses and QSBS holding periods roll from each year to the next.
85. **Exit modeling.** One entity can be sold in one projected year, closing on December 31 for a single lump sum. An asset sale allocates the price to the register's equipment and real property (at values entered, or tax basis if blank, flagged), other asset basis entered, and goodwill (Sec. 1060 residual). A C corporation asset sale pays corporate tax and then liquidates (Sec. 331, 336). A pass-through asset sale flows gain on the K-1s and liquidates (Sec. 331 or 731). A stock or interest sale is capital gain over the owner's basis; a partnership interest sale treats the share of Sec. 1245 recapture as ordinary (Sec. 751(a)). Schedule C and disregarded entities are always asset sales (Rev. Rul. 99-6). Installment sales, earnouts, Sec. 338(h)(10) and 336(e) elections, working capital, liabilities and state sourcing are not modeled; each is flagged. Outside and entity owners' shares of the exit are shown as not modeled.
86. **QSBS on an exit only when a user checks the box,** and only for C corporation stock sold in a stock sale. The holding period tier comes from the planning input and the cap from the rate table (Sec. 1202 as amended by P.L. 119-21). The result carries a flag that a Partner must review the Sec. 1202(c), (d) and (e) facts before it is shown to a client.
87. **NIIT on an exit.** Gain allocated to an owner who materially participates is excluded from net investment income (Sec. 1411(c)(4)); the deemed asset sale computation of Reg. 1.1411-7 is simplified and flagged.
88. **CSV asset import is all or nothing.** Every row is checked first (columns, class, dates, amounts, Sec. 179 not over cost); any problem returns every error and nothing is saved. Up to 2,000 rows per import. The assistant can add, edit and remove assets, set the multi-year settings and run the projection, through the same proposal and apply flow (decision 67).

## Accounting and finance section (12/22/26, at Mark's request)

89. **Finance works per company, not per plan.** Each client entity has its own monthly books, closes, scorecard, 13-week cash model and QofE. Plans are not changed by anything in this section, and nothing here writes to QuickBooks.
90. **Books are stored as fiscal year-to-date trial balances at each month end,** debits positive. Monthly activity is the difference between two month ends (or the balance itself in the first fiscal month). A month without the prior month end shows balance sheet only and is flagged. An imported trial balance must balance to the cent and is all or nothing; new accounts it names are created as manual accounts.
91. **Statement groups.** Every account maps to one of 21 statement groups by its QuickBooks type and name (interest, depreciation, taxes and owner items are found by name). A user can override the group per account; the override is used in every report. An account with no group is left out and flagged.
92. **Month-end close.** The first close for a company uses the firm checklist (seed/close_checklist.csv, 21 tasks); later closes roll forward the latest earlier close, with assignees and reviewers. Due dates are business days after month end (weekends skipped, holidays not modeled). Tasks go open, in progress, prepared, reviewed (or not applicable). The reviewer must differ from the preparer. A month can be closed only when every task is reviewed or not applicable; a closed month is read only until a Partner or Manager reopens it (new CLOSE_BOOKS permission).
93. **Automated close checks report, never fix.** Checks cover undeposited funds, negative cash, A/R and A/P aging tying to the balance sheet, uncategorized accounts and a balanced trial balance. A failed tie says "Do not plug"; the difference is investigated in QuickBooks.
94. **Scorecard follows EOS:** one owner, one goal (at least, at most or exactly), 13 periods, green or red. Book metrics (20 definitions, each with its formula on the screen) fill in monthly from the books; activity measurables are entered weekly or monthly. Weeks end Friday.
95. **13-week cash forecast** ports the firm's daily liquidity model: weeks end Friday; past-due items land from week 1; A/R collects at due date plus 7 days for current items and on aging-bucket curves for past-due items, with the rest held back; A/P pays on due date (past due over weeks 1 to 4); scheduled billings collect on autopay or manual lags; recurring lines use once, weekly, every two weeks, 15th and last, monthly, quarterly or spread schedules with optional caps; overrides change one customer, vendor or billing. The firm's Ignition and Karbon feeds are not part of client models; scheduled billings are entered or imported. Beginning cash defaults to month-end book cash and should be updated to the bank balance.
96. **Rolling QofE.** Reported EBITDA is net income plus interest, taxes, depreciation and amortization by statement group. Adjustments are entered by month in six categories with support, and roll into adjusted EBITDA, trailing twelve months, and net working capital (current assets less cash, less current liabilities less current debt) with a 12-month average peg. Adjustments without support are flagged.
97. **Valuation calculator is not a valuation.** Enterprise value is TTM EBITDA times a low, base and high multiple (defaults 3x, 4x, 5x, user set); equity value bridges debt, cash, the NWC difference to the peg and transaction costs. The screen and reports say it is a planning estimate, not a valuation opinion. Multiples and conclusions go through Mark or Sami.
98. **DSCR** is EBITDA less maintenance capex, cash taxes and distributions (plus a replacement salary adjustment when entered) over existing plus new annual debt service. The new loan is a level payment (default 10 years); existing service defaults to trailing interest; the lender minimum defaults to 1.25x. Fewer than 12 months of books are annualized and flagged.
99. **Month-end report and board pack are HTML with browser print,** marked DRAFT, in Archia and Plus Jakarta Sans, with saved commentary. The board pack covers a fiscal quarter with the prior quarter and prior year quarter, the 13-week cash summary, scorecard and QofE summary.
100. **QuickBooks pulls stay read only:** trial balance reports for each month and the aged receivables and payables detail reports, queued as background work. A failed pull is recorded on the company and in the audit log.

## Families, companies and deals (12/22/26, at Mark's request)

101. **Three record kinds, one tenant table.** Every family, company and deal is a tenant row with a kind. Each has its own team; the roles Partner, Manager, Preparer and Viewer apply per record, and the firm role is a ceiling (both must allow an action). Admin and firm-wide Partner see every record, as before.
102. **Companies are linked to families, not inside them.** A link (family to company, relation owner) carries the family's direct share. One company can be linked to several families. The family team inherits access to the family's companies; a company-only team does not see the family. A family request reads and writes the family and its companies; a company request sees only the company.
103. **Deals are visible only to the deal team.** A deal links to its client side (families and companies, relation party) read only, and to its target. Party links do not give the family or company team any access to the deal, its name or its rows; only owner links are visible from the owned side. Linking a record to a deal needs Manager or Partner on that record (or a firm-wide role), because it gives the deal team read access.
104. **Row-level security uses two lists.** Each request sets the tenants it may read and the tenants it may write (session settings app.read_tenants and app.write_tenants); every tenant table's policies check them. Non-members still get 404 on every route. Background jobs read and write only the record they were queued for.
105. **Migration 0010 converts each client to a family.** Each entity becomes a company record with the same id for the entity row, its books, closes, scorecard, QofE, fixed assets and QuickBooks connection moved to the company, and an owner link with today's direct ownership by the family's people. EINs and QuickBooks refresh tokens are re-encrypted for the company. Plans, people, ownership charts and teams stay with the family. The migration cannot be reversed in place; restore from backup if needed.
106. **Business tax: both views, one calculation.** A company can have its own business tax plans (its return only). A family plan computes each company with the same engine and passes each owner's K-1 share into the 1040. See decision 115 for where the company's figures come from.
107. **Removing a company from a family.** If another family also owns the company, the family's link and its own rows for the company (its people's shares, its plans' books for it) are removed and the company stays. Otherwise the company and its data are deleted and the company record is marked deleted (kept for the audit trail).
108. **Deal stages are separate by side:** sellside readiness, CIM, marketing, LOI, diligence, close; buyside screening, IOI, LOI, diligence, close. Status is active, closed or terminated.
109. **Buyside targets.** A target the firm does not serve is a deal-only company whose books the deal team keeps (inherit link from the deal). After a buyside close, a Manager or Partner on each buying family can promote it to a regular company owned by those families; the deal keeps its link for history.
110. **Deal QofE builds on the company's.** The deal QofE runs the same rolling QofE on the target's books with the company's own adjustments plus diligence adjustments that stay with the deal, and the deal's own valuation and DSCR inputs. Snapshots freeze the QofE, NWC and terms at a point (LOI, bring-down, close).
111. **NWC true-up and terms.** The peg is the trailing 12-month average or a negotiated amount; the purchase price adjustment is closing NWC less the peg, with no adjustment inside an optional collar and only the excess beyond it paid. Cash to seller at close is headline price less seller note, earnout and rollover, plus the NWC adjustment, less debt paid off, transaction costs and escrow. Earnouts are shown at full value; no probability weighting or present value.
112. **Seller's tax model reuses the exit engine (decision 85)** on a selling family's plan, once as an asset sale and once as a stock sale, read only with exactly the family's own data. The deemed asset sale under Sec. 338(h)(10) or 336(e) is shown as the asset sale column and flagged; the elections' eligibility and the buyer's side are not modeled. Allocation values are the deal team's entries (Sec. 1060). Results are drafts for review; international, gift and estate questions go to Maher.
113. **Diligence request list** starts from a standard 19-item list (financial, tax, legal, HR, operations, IT) that can be added to and edited; each request is requested, received, reviewed or not applicable, with owner and due date. Valuation marks record enterprise value at a date by multiple, IOI or LOI, offer, appraisal or other.
114. **Deal structure charts** are before and after ownership lists (owner, owned, percent) saved on the deal. The before chart can start from the client families' charts. They are planning diagrams; they do not change any family chart.
115. **The family plan takes the K-1 from the company's plan.** For each company a family owns, the family plan uses the company's own business tax plan for the same tax year when it has committed books for that plan's dates (the newest one if there are several): its books, projection methods, overrides and entity-level planning inputs. The family's own books, projections and overrides for that company are then not used; editing them from the family plan is refused and the screens link to the company plan. Owner-level inputs (basis, distributions, material participation) stay in the family plan. Without such a company plan, the family plan uses its own books for the company as before. The company plan may use a different books-through date; the screen shows it. A change in the company plan makes the family plan's calculation out of date.
116. **Deal assistant.** Each deal has its own assistant chat, one per user, using the same Claude tool loop, prompt caching, file attachments and Apply or Reject proposals as the plan assistant (decisions 67 to 77). It reads the deal, the deal QofE, NWC and terms, the request list, valuations, snapshots and the seller's tax model, and proposes stage, status, dates, terms, NWC, valuation and DSCR inputs, requests, deal QofE adjustments, valuation marks and snapshots. Changes apply through the deal screens' own functions, so role checks and the audit trail apply. It cannot change parties, the target, the team or delete records. Only the deal team can open it, because the deal record is visible only to them (decision 103). Families and companies use the plan assistant inside their plans.
117. **Assistant output is a draft.** Both assistants say so in the panel and in their instructions; tax positions need a cited authority, Sec. 338(h)(10), 336(e), 1060 and installment questions need a Partner's review, and the escalations to Maher and the fee contacts apply.

## Atlas brand (12/22/26, at Mark's request)

118. **The app is named Atlas.** The header and sign-in screen show the Edler Zain compact logo (mark and stacked name, SVG supplied by Mark, `web/public/edler-zain-logo.svg`), a hairline divider and "Atlas" in Geist (`web/components/AtlasLogo.tsx`).
119. **Type is Geist with Geist Mono for figures** (option D of the Atlas font preview, chosen by Mark). This departs from the firm's web standard of Archia headings and Plus Jakarta Sans body, by Mark's decision for this app. Numbers marked `tabular-nums` or `.num` use Geist Mono so columns line up. The background stays white; the primary color is the firm's teal (#014751) with the firm green (#37A18B) as the focus accent, replacing the earlier indigo.

## Tax compliance workpapers (12/24/26, at Mark's request)

120. **A return is a record of its own.** Each business return (1120-S, 1065, 1120) lives on the company; each Form 1040 lives on the family. One return per client per tax year. The tax year is the year the tax year begins: a June 2027 year end is the 2026 return. Status runs in prep, in review, ready to file, filed. Ready and filed need Manager or Partner, and ready needs every section reviewed. A filed return is read only until reopened.
121. **The owning family opens its companies' returns.** A company request sees only the company (decision 102), so owners recorded on the family are not visible from the company page; the workpaper says so. Opened from the family, the same return shows the K-1s, basis and Schedule M-2. Both routes use the same row-level security; non-members get 404.
122. **The trial balance of record is the month-end balance at the year end** in the Accounting and finance module (QuickBooks pull or import), plus book adjusting entries kept on the return. Entries must balance. Book income is the negative sum of income and expense accounts; the balance sheet check is assets less liabilities, equity accounts and current-year income. Mapping an account to a tax line here changes the shared mapping, as on the plan screens.
123. **Book to tax runs on the planning engine.** The adjusted trial balance, mapped by tax line, goes through the same entity calculation as planning, with the fixed asset ledger's tax depreciation and gains and the sum of entered book-tax differences as inputs. Schedule M-1 starts at book income, adds the computed meals and entertainment (permanent), depreciation and disposal differences (temporary) and guaranteed payments on Form 1065, then each entered difference on its catalog line. The workpaper ties M-1 income per return to the computed return and flags any difference.
124. **Every entered difference needs an authority, a kind and an M-1 line.** The M-1 and M-3 line catalog is `seed/schedule_m_lines.csv`, taken from the current IRS forms (1120, 1120-S, 1065 and Schedules M-3). The M-3 requirement test uses the rate table thresholds ($10 million total assets; for Form 1065 also $35 million receipts), on trial balance total assets only. Temporary differences roll forward: beginning cumulative plus current year equals ending, carried to next year's return.
125. **Fixed asset ledger.** Tax figures come from the fixed asset register (MACRS by formula). Each asset has a book method: same as tax, straight-line over a book life in months (full month in the month placed in service, none in the month of disposal) or none. Ledger book depreciation is compared to depreciation expense on the trial balance. Formula MACRS can differ from the IRS optional tables by cents to dollars; the tax software's figure governs.
126. **State apportionment weights are rate table rows,** never code: apportion_sales_weight, apportion_payroll_weight and apportion_property_weight per state. Seeded 2026: Maryland single sales (Tax-Gen. § 10-402(d)(2)(v), checked), Virginia double-weighted sales (§ 58.1-408(A), checked), D.C. single sales (§ 47-1810.02(d-1), not yet checked). A factor with no everywhere amount drops out and the remaining weights apply. Property is the average of beginning and end. A state without rows is flagged. Special industry formulas are not modeled.
127. **Basis and Schedule M-2 reuse the basis engine.** Distributions default to the books' distributions account times each owner's percentage. Permanent add-backs on an M-1 "other expenses" or meals line reduce basis, AAA and tax capital as nondeductible expenses. Form 1120-S M-2 is the AAA only (the Sec. 1368(e)(1)(C) ordering rule and other adjustments account are not modeled); Form 1065 M-2 is tax basis capital; Form 1120 M-2 is retained earnings per books.
128. **Sign-offs per section.** Each workpaper section has a preparer and a reviewer sign-off with name and time; the reviewer must be a different person with Manager or Partner. A change after review is not blocked but clearing a sign-off resets the return to in review.
129. **Individual returns run on a document list.** A new 1040 starts from a standard list (`seed/doc_items.csv`) plus one K-1 item per company the person owns; next year copies this year's list. Items can be added, renamed or marked not applicable. Each item has typed fields that feed the pre-calculation. A K-1 with no amounts keyed uses the K-1 from that company's Atlas return; keyed amounts replace it (no Sec. 199A detail then).
130. **Documents are stored in Atlas for now** (25 MB a file, 300 MB a return; PDF, images, Excel, CSV and text, checked by content). SharePoint stays the system of record for client files; a sync to the client's SharePoint folder is a later step and needs Mark's decision.
131. **Prep binder** is one PDF built in the background: cover, index with page numbers, the pre-calculation and review points, then each item's PDFs and images in list order with bookmarks. Spreadsheets and text files are listed, not merged. Each build is a new version.
132. **CCH hand-off is an input listing, not an import file.** The Excel export lists every keyed amount by document and box with the pre-calculation, for data entry and tie-out in CCH Axcess. Building a CCH .dat import file is a later step. Pre-calculations and workpapers are drafts; a qualified team member reviews every number before it goes into the tax software or to a client.

## SharePoint copies and CCH import (12/24/26, at Mark's request)

133. **SharePoint stays the system of record; Atlas copies to it.** Each family or company has a SharePoint client folder (path from the client files library root, set in client settings). Every tax document uploaded to a return, and every prep binder version, is copied in the background to `{client folder}/{tax year}/Tax/Source Docs & Workpapers/`, the folder protocol's place for tax source documents and workpapers. The client folder must already exist; the year, Tax and Source Docs & Workpapers folders are created when missing. Folders are matched on the trimmed name because some client folders carry trailing spaces. Atlas never overwrites or deletes a SharePoint file: a name in use gets a new name, and deleting a document in Atlas leaves the SharePoint copy. Each copy's status (copying, copied with link, failed with reason) shows on the document and binder; "Copy to SharePoint" retries failures and catches up earlier uploads.
134. **SharePoint access is app-only through Microsoft Graph,** using GRAPH_CLIENT_ID, GRAPH_CLIENT_SECRET and SHAREPOINT_DRIVE_ID on the API and worker (with ENTRA_TENANT_ID). Mark sets these in Render; the app registration needs Files.ReadWrite.All or Sites.ReadWrite.All. Without them nothing is copied and the screens say SharePoint is not set up.
135. **CCH Axcess import file (.dat) for Form 1040.** Built from the amounts keyed on the document list, in the format the cch-tax-prep skill documents: UTF-16LE, CRLF, current-year fields only (never the .{NUM}M prior-year fields), whole dollars rounded half up except fields marked exact cents. Form and field numbers come only from `seed/cch_field_map.csv`; every row names its source and is unverified until confirmed with Field Tag in CCH. Amounts without a row are listed on the CCH tab and the Excel input listing as "Key by hand". Business return .dat files are not built.
136. **The .dat header comes from last year's CCH export.** The preparer uploads last year's recall file (Return Manager > Utilities > Tax Data > Export); Atlas copies its header line with the year changed, so the client ID, SSN, flags and office match CCH. Atlas does not compose a header on its own. The same file drives the year-over-year check on mapped forms (MISSING, CHANGED over 10 percent or $5,000, NEW). The recall file holds the SSN: it is never logged, the audit trail keeps only the year and client ID, and the API returns only the year, return type and client ID.
137. **The field map comes from the firm vault's "CCH Field Mappings - Detail" note** (reverse-engineered from 620+ CCH Axcess .dat exports), read 12/24/26 with Mark's approval. 36 rows on 9 forms: W-2 (180), 1099-INT (181), 1099-DIV (182), 1098 (206), Schedule A medical (131), taxes (132) and contributions (135), and K-1s from Forms 1120-S (120) and 1065 (185). Payer names go in each form's name field. The three Schedule A forms hold one total, so amounts from several documents are added into one entry and flagged. A K-1 with no amounts keyed takes ordinary income, guaranteed payments, interest, dividends and capital gains from the company's Atlas return. Not mapped (key by hand): W-2 box 12 (needs the code letter), brokerage 1099-B detail (form D-1 is per transaction), 1099-MISC, NEC and K (no numeric form ID for MISC), estimated payments (form 332 is by quarter; Atlas keeps a total), personal property taxes, K-1 rental and charitable amounts (box codes not confirmed), and the owner field (.30, T/S/J), which CCH defaults.
138. **Rounding follows the vault where the two firm sources differ.** The vault, built from real CCH exports, rounds 1099-INT box 1 to whole dollars; the cch-tax-prep skill says not to round it. Atlas follows the vault and the row's source names the conflict for review. Exact cents: W-2 state tax withheld (.88) and 1098 mortgage interest (.41).
139. **Pre-calculation fix: W-2 elective deferrals were subtracted twice.** W-2 box 1 already excludes elective deferrals, but the 1040 engine starts from gross pay and subtracts deferrals within the Sec. 402(g) limit. The compliance pre-calculation now adds the box 12 deferrals back before the engine runs, so wages equal box 1 (plus any excess over the limit, which is taxable). Planning, which enters gross pay, is unchanged.
140. **Claude works in Atlas through an MCP connector, not a browser.** The API serves the Model Context Protocol at `POST /mcp` (streamable HTTP, stateless JSON replies). Each tool calls an Atlas API route in process with the caller's own Entra token, so firm and record roles, row-level security, 404s for non-members and the audit log apply exactly as on screen; nothing in the connector reads the database directly. Browser automation was rejected: slower, breaks when a screen changes, and Atlas could not tell its clicks from the user's.
141. **The connector's tools are reads plus four kinds of edits.** Reads: clients, entities, taxpayers, plans and plan results, returns, the workpaper and pre-calculation, the CCH import report, binders. Edits: add a 1040 document, key its amounts or mark it received, add or change a book-to-tax row (authority required, as on screen), build a prep binder. No deletes, sign-offs or return status changes. A tool rejects arguments it does not list. The server instructions tell Claude that its output is a draft for review and to cite authority.
142. **Sign-in uses the firm's Entra tenant.** `/.well-known/oauth-protected-resource` names Entra as the authorization server; a missing or invalid token gets 401 with that metadata link. Entra does not register clients dynamically, so the claude.ai custom connector takes a client ID and secret from an Entra app registration with redirect URI `https://claude.ai/api/mcp/auth_callback` and permission to the Atlas API scope (`MCP_OAUTH_SCOPE`, default `{ENTRA_API_AUDIENCE}/.default`). Each person signs in as themselves; there is no shared service account.
143. **Clients get a portal, not the staff app.** A client is a record member with the new "client" role. That membership opens only `/portal/...`; staff routes still require a firm role, and a client membership never counts toward staff access (a Manager given only client access to a record gets 404 there). People with no firm role who sign in see the portal shell and nothing else.
144. **The portal reads one record in a read-only database scope.** The write scope is set to a record id that matches nothing; posting a comment or logging a download opens the record for that one transaction. Families and companies show tax plans, return status and the 1040 document checklist (names, payers and status, no amounts); deals show stage, description, dates and the document request list. Valuations, QofE adjustments, workpapers, trial balances, internal notes and working calculations never reach the portal.
145. **Clients see a tax plan only after a Manager or Partner shares a reviewed PDF.** Sharing sets `shared_at` on that deliverable and is audited; it can be taken back. The portal then shows the PDF and four headline numbers from the same calculation (total, federal, individual state, entity state) with a note that they are projections, not a guarantee. This keeps AI and draft output behind firm review, per firm standards.
146. **Clients comment by section; the firm answers on the record's Client portal tab.** Sections are general, each plan, each return, each 1040 document, the deal overview and each deal request; the server checks the section exists on that record. Staff reply, and mark client comments resolved. Comments are stored per record with RLS like every other record table.
147. **Clients sign in through Entra as B2B guests.** No second identity provider: an outside client is invited as a guest of the firm tenant with no app role, which is what marks them as a client. Client access can be added on the Client portal tab, or from configuration (`CLIENT_ACCESS_GRANTS`, applied by the seed on deploy, idempotent, never changes a staff membership, logs record kinds and ids only).
148. **The app is renamed Gameplan** (12/26/26, at Mark's request). The header, sign-in screen, browser title, client portal, MCP connector (server name `gameplan`) and messages say Gameplan; the logo component is `AppLogo` and the field map column is `app_field`, so a future rename touches only display text. Entries above that say Atlas mean the same app. Render service names and URLs (`ez-taxplan-*`) are unchanged.

## Firm domain and client sign-in (12/26/26, at Mark's request)

149. **Gameplan moves to the firm domain.** The web app is served at `gameplan.edlerzain.com` and the API, including the Claude connector, at `gameplan-api.edlerzain.com`, set as custom domains in `render.yaml`. Render cannot rename an `onrender.com` address, so the old `ez-taxplan-*` addresses keep working and nothing breaks while DNS changes. `WEB_ORIGIN` moves to the new address only after both domains are verified, together with the Entra redirect URIs.
150. **Firm and client sign-in are separate pages.** `/` is the team page: Microsoft only, for Edler Zain accounts. `/portal/login` is the client page: Google, Microsoft (personal, work or school), an emailed magic link, or an emailed 6-digit code. Entra B2B guests (entry 147) still work.
151. **Client sign-in ends in a Gameplan session, not a Microsoft token.** A signed HttpOnly cookie (HS256, key derived from `STATE_SIGNING_KEY`, 12 hours, SameSite Lax, Secure on HTTPS) names a verified email and carries no firm role, so it opens the client portal and nothing else (staff routes and the connector return 404 or 401). Requests that change data must also send the `X-Gameplan-Client` header, which a cross-site form cannot set. A staff bearer token always wins over the cookie.
152. **Only verified emails sign in.** Google requires `email_verified`. Microsoft accepts personal accounts and work or school accounts only when Microsoft marks the email domain verified (`xms_edov`). Both use authorization code with PKCE, state and nonce, and the ID token is checked against the provider's keys, issuer and audience. Magic links and codes are single use, expire in 15 minutes, are stored only as keyed hashes, allow 5 wrong codes, and are limited to 5 requests an hour per address. The answer is the same whether or not an address has access, and mail goes only to addresses with client access. The magic link token sits in the URL fragment so it never reaches a server log.
153. **Sign-in email goes from one firm mailbox through Microsoft Graph** (`PORTAL_MAIL_SENDER`, using the SharePoint app credentials with Mail.Send). It is transactional sign-in mail the client asked for, with the firm address; client correspondence stays a draft for its sender (firm rule). Each option appears on the client page only when its settings are present: `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`, `PORTAL_MS_CLIENT_ID`/`PORTAL_MS_CLIENT_SECRET` (a multitenant plus personal account app registration), and the mail settings.
