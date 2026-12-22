# Development Log

## Phase 1: Project foundation

**Delivered**

- Django 5.2 project `config` with settings read from environment variables,
  PostgreSQL through `DATABASE_URL` and SQLite fallback.
- Production security settings that switch on when `DJANGO_DEBUG=False`.
- 24 registered apps: 2 support apps (`core`, `website`), 7 shared, 7
  Business, 8 Impact. Only `accounts` has a model.
- `accounts.User`: custom user model with email sign-in, plus admin.
- Sign in, sign out, registration, and a signed-in workspace page.
- Design system (`static/css/nexalix.css`) with Business and Impact themes.
- Three layouts and eleven reusable template components.
- Nine public website pages.
- Blueprint documents 01 to 08.

**Verified**

- `python manage.py check`: no issues.
- `python manage.py check --deploy` with production variables: no issues.
- `python manage.py makemigrations --check`: no pending changes.
- `python manage.py test`: 15 tests pass (user model, sign-in, sign-out,
  registration rules, every public page).

**Not yet built at the end of Phase 1**

Everything listed under Phases 2 to 6 in `08-backlog.md`. Product apps are
empty skeletons; there are no organizations, dashboards or business data
yet.

## Phase 3: Nexalix Business setup

**Delivered**

- `BusinessProfile` for SME trading name, industry, tax identifier, optional
  currency and optional fiscal-year start month.
- `Branch` with organization scoping, contact/location fields, status, unique
  organization-local codes and at most one headquarters per organization.
- SME setup and branch pages require organization update permission and resolve
  the organization through the signed-in user's active membership.
- Existing SME organizations receive a business profile migration; new SMEs
  receive one during organization creation.
- Organization product type is fixed after creation so a Business setup cannot
  be switched into an NGO organization through the settings form.
- `Customer` management with tenant-scoped list, search, category and status
  filters, create/edit/detail, changed-field history, and filtered CSV export.
- Customer history is append-only and stores field names rather than historical
  contact values. CSV export excludes notes and tax identifiers and escapes
  spreadsheet formulas.
- SME finance ledger with income and expense entries, organization-local
  expense categories, optional branch assignment, date/category/type/currency
  filters, per-currency totals and filtered CSV export.
- Posted transactions are immutable. Corrections create linked opposite
  entries; expense details and ledger transactions are saved atomically.
- No default currency is assumed. A configured business profile currency can
  prefill a form, and each ledger entry stores its own currency code.

**Verified**

- Customer create, update, history, permissions, export and cross-tenant tests
  pass with the full suite; SME profile, branch and finance permission/isolation
  tests pass as well.
- Django system check passes and migrations are applied to the local SQLite DB.

**Next**

- Business dashboard and financial reports, following `08-backlog.md`.

## Phase 3: SME invoicing and payments

**Delivered**

- Organization-local invoice numbering, customer and issuer detail snapshots,
  draft editing, item quantity/price/discount calculations and optional,
  explicitly entered tax rates.
- Invoice issue freezes invoice details. The invoice list and detail page show
  balances, partial/full payment status and overdue status; issued invoices
  can be downloaded as PDFs.
- Payment records are immutable and each payment posts a matching income
  `Transaction` in the same database transaction. Payment values are checked
  against the outstanding balance and invoice currency. Reversing a payment's
  ledger entry marks the payment reversed and recalculates the invoice balance
  and status.
- Invoice and payment pages enforce active SME membership and invoicing
  permissions. Customer and branch choices are restricted to the current
  organization. Invoice and PDF links are available from the SME workspace.
- No tax jurisdiction, default currency, due-date term or payment provider is
  assumed. The invoice currency can be prefilled from the business profile.

**Verified**

- 10 invoicing tests pass, including totals, numbering, snapshots, draft freeze,
  partial/full payment, finance ledger linkage, overpayment rejection,
  overdue status, tenant isolation and PDF download.
- Full suite: 95 tests pass. Django system check passes, no pending model
  changes, and the invoicing migration is applied to the local SQLite DB.

**Next**

- Business dashboard and financial reports.

## Signed-in SaaS workspace dashboard

**Delivered**

- Reworked the authenticated application shell with a responsive collapsible
  navy sidebar, permission-aware tenant navigation, Lucide-style inline SVG
  icons, workspace switching, organization search and account controls.
- Replaced the workspace landing page with permission-scoped KPIs, a six-month
  interactive organization chart, organization directory table, recent
  activity and role-aware quick actions.
- Modernized the organization directory and retained the existing organization,
  team, subscription, profile and security routes. Modules without implemented
  backend screens are labeled unavailable instead of linking to dead pages.

**Verified**

- Django system check passes. Account, organization, membership and
  subscription page suites pass (49 tests).

## Phase 4: NGO project management

**Delivered**

- Tenant-owned NGO projects with unique organization-local references,
  lifecycle status, project summary and date validation.
- Project teams can be assigned from active memberships in the same NGO;
  cross-organization and suspended memberships are rejected.
- Project objectives track status, target dates and 0–100% progress.
- NGO routes enforce the existing `impact.projects` permissions and scope all
  project, team and objective lookups to the resolved organization.
- Added the project list and detail workflows, search and status filters,
  project edit/delete, team management, and objective create/edit/remove.
- Connected project counts, recent projects and quick actions to the NGO
  dashboard and added permission-aware project navigation.

**Verified**

- Django system check passes, the initial `impact_projects` migration is
  applied locally, and no model changes are pending. No test suite was run for
  this change.

**Next**

- NGO activities, followed by monitoring and reporting workflows.

## Phase 4: NGO activity management

**Delivered**

- Project-linked activities with status, priority, progress, start date, due
  date, and an optional assignee from the active NGO team.
- Activity creation and updates validate project and assignee tenant ownership;
  list, detail, edit, and delete pages are scoped to the active NGO and guarded
  by `impact.activities` permissions.
- Added search, project/status/priority filters, project detail integration,
  permission-aware sidebar navigation, and recent activities on the NGO
  dashboard.

**Verified**

- Django system check passes, the initial `impact_activities` migration is
  applied locally, and no model changes are pending. No test suite was run for
  this change.

**Next**

- NGO monitoring indicators and results.

## Phase 4: NGO monitoring and results

**Delivered**

- Indicators link to NGO project objectives and store a unit, baseline, target,
  direction, reporting frequency, and active state.
- Reporting periods capture date ranges, targets, and submission deadlines.
- Result submissions enter a pending-review queue; authorized reviewers can
  approve and record a result or request a revision. Approved results are
  stored against their period and source submission.
- Added tenant-scoped indicator and period pages, search and filters, a review
  history, permission-aware monitoring navigation, and dashboard counts.

**Verified**

- Django system check passes, the initial monitoring migration is applied
  locally, and no model changes are pending. No test suite was run for this
  change.

**Next**

- Programme reports, beneficiaries and grant tracking.

## Phase 4: NGO beneficiaries and consent

**Delivered**

- Added a minimal beneficiary registry with organization-local references,
  participant type, broad age bands, locality, and active/inactive/archive
  status. Date of birth and direct contact fields are not collected.
- Beneficiaries can be enrolled in organization-owned projects and enrollment
  status can be updated.
- Consent grant and withdrawal events are append-only, scoped to participation,
  data use, or photo/media use, and retain who recorded each change.
- Registry and consent screens require the dedicated beneficiary permissions;
  tenant-scoped search, filters, detail, and edit pages are available.
- Added permission-aware NGO navigation and an active beneficiary dashboard
  count.

**Verified**

- Django system check passes, the initial `impact_beneficiaries` migration is
  applied locally, and no model changes are pending. No test suite was run for
  this change.

**Next**

- NGO donor and grant tracking.

## Phase 4: NGO donors, grants, and budgets

**Delivered**

- Donor records with organization-scoped contacts and active state.
- Grant opportunity and award lifecycle with requested and awarded amounts,
  deadlines, date ranges, and an explicitly entered three-letter currency.
- Project budget allocations record allocated and spent amounts by category,
  with remaining budget calculated per allocation.
- Added donor and grant search, status filters, budget management, tenant
  scoping, role-aware NGO navigation, and dashboard grant counts.

**Verified**

- Django system check passes, the initial `impact_grants` migration is applied
  locally, and no model changes are pending. No test suite was run for this
  change.

**Next**

- Programme reports and mapping, then SME suppliers and inventory.

## Phase 4: NGO programme reports

**Delivered**

- Generate immutable, organization-scoped snapshots for a selected project and
  reporting window.
- Reports summarize objectives, activities, approved monitoring results,
  beneficiary enrollment counts, and project budget allocations. They flag
  missing indicators, periods, results, and activity deadlines.
- Reports export as PDF or CSV and do not include beneficiary names.
- Added a dedicated report creation permission, including assignments for
  existing owner, administrator, and manager roles.

**Verified**

- Django system check passes, the reporting migration is applied locally, and
  no model changes are pending. No test suite was run for this change.

**Next**

- GIS mapping, then SME supplier and inventory workflows.

## Phase 3: SME supplier management

**Delivered**

- Tenant-owned supplier records with contact, tax, category, address, payment
  terms, and active/inactive state.
- Supplier list search, category and status filters, detail and edit pages,
  append-only changed-field history, and filtered CSV export.
- Added a permission-aware SME navigation link, dashboard supplier count, and
  quick action.

**Verified**

- Django system check passes, the initial `business_suppliers` migration is
  applied locally, and no model changes are pending. No test suite was run for
  this change.

**Next**

- SME inventory and stock ledger, then purchase orders and analytics.

## Phase 3: SME inventory and stock ledger

**Delivered**

- Product categories and tenant-scoped product records with SKU, unit, reorder
  level, preferred supplier, and active state.
- Stock on hand is derived from an append-only ledger of receipts, sales,
  returns, and manual in/out corrections.
- Stock-out entries are checked against available quantity while holding a
  product row lock; overselling the recorded stock is rejected.
- Added product search, category and stock-level filters, product details,
  ledger history, low-stock dashboard counts, and permission-aware navigation.

**Verified**

- Django system check passes, the initial `business_inventory` migration is
  applied locally, and no model changes are pending. No test suite was run for
  this change.

**Next**

- Purchase orders that receive stock into the inventory ledger.

## Phase 3: SME purchase orders and receiving

**Delivered**

- Draft organization-scoped purchase orders with sequential order numbers,
  supplier, currency, expected date, notes, product lines, quantities, and cost.
- Issue and cancel actions enforce purchase order state transitions.
- Partial deliveries update received quantities and add receipts to the
  append-only inventory ledger atomically; receipt quantities cannot exceed
  the remaining order quantity.
- Added order search and status filters, supplier order history, dashboard
  open-order counts, and a role-aware purchase order navigation link.

**Verified**

- Django system check and migration consistency check pass; the purchase order
  migration is applied locally and all five screens and nine named routes load.
- No test suite was run for this change.

**Next**

- NGO mapping, followed by shared audit logs and notifications.

## Phase 3: SME analytics

**Delivered**

- Tenant-scoped SME analytics with date filters limited to one year, invoice
  activity by month, overdue invoice counts, new customers, and finance totals.
- Invoice and payment totals are grouped by currency; finance net totals account
  for immutable reversal entries.
- Added top customer billing summaries and a filtered CSV export of invoices
  and finance ledger entries.
- Analytics, invoices, finance, and customer data each respect their own
  organization permission, and analytics is available in the SME navigation.

**Verified**

- Django system check and migration consistency check pass; analytics template
  and named routes load, and the summary query completes against the local DB.
- No test suite was run for this change.

**Next**

- NGO mapping and dashboards, then shared audit logs and notifications.

## Phase 4: NGO programme locations

**Delivered**

- Organization and project scoped programme locations with validated decimal
  latitude and longitude, type, description, and active state.
- Added project and status filters, a coordinate grid overview, and filtered
  GeoJSON FeatureCollection export.
- Added dedicated view, create, update, and delete capabilities. Existing
  owner, administrator, and manager roles receive management access; staff and
  viewers keep read access.
- Added active location counts and a location quick action to the NGO dashboard.

**Verified**

- Django system check and migration consistency check pass; location schema
  and GIS permission migrations are applied locally. Templates and key routes
  load. No test suite was run for this change.

**Next**

- Shared audit logs and notifications, followed by production readiness work.

## Phase 2: Shared audit logs and notifications

**Delivered**

- Added append-only organization audit events with actor, action, resource,
  timestamp, safe operational metadata, and optional request source details.
- Added a permission-gated, tenant-scoped, filtered read-only audit viewer and
  formula-safe CSV export.
- Recorded changes across organization settings, membership and role actions,
  subscriptions, SME finance/invoicing/inventory/suppliers, and NGO project,
  activity, result, beneficiary, grant, report, and location workflows.
- Added per-user notifications with active-membership isolation, unread counts,
  inbox filters, mark-read controls, and topbar dropdown access.
- Added targeted alerts for activity assignments, invoice payments, reviewed
  indicator results, and accepted organization invitations.

**Verified**

- Django system check and migration consistency check pass; audit and
  notification migrations are applied locally. Templates and named routes load.
- No test suite was run for this change.

**Next**

- Production readiness: security settings, backup and restore, error reporting,
  and deployment configuration.

## Phase 6: Production deployment foundation

**Delivered**

- Added Gunicorn, an unprivileged Docker runtime, and a platform release phase
  that applies migrations and collects static assets before workers start.
- Added production WhiteNoise static serving, explicit SMTP settings, trusted
  host and proxy configuration guidance, and configurable HSTS subdomain and
  preload flags.
- Added low-information liveness and database readiness endpoints.
- Documented deployment environment, backup and restore expectations, logs,
  health checks, and persistent media requirements.

**Verified**

- Django application checks pass with development settings and migration state
  is consistent. Production WhiteNoise runtime could not be loaded in the
  current offline environment because the new dependency is not installed;
  it is listed in `requirements.txt` for deployment builds.
- No test suite was run for this change.

**Next**

- Run permission and tenant-isolation integration coverage, then rehearse a
  production database backup restore and configure external error reporting.
