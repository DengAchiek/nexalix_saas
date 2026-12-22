# 8. Phased Development Backlog

Each item is completed, checked and logged before the next begins.

## Phase 1: Project foundation - DONE

- [x] Django project, settings from environment variables
- [x] PostgreSQL through `DATABASE_URL`, SQLite fallback
- [x] Application structure for shared, Business and Impact apps
- [x] Custom user model with email sign-in
- [x] Sign in, sign out, registration
- [x] Static and media configuration
- [x] Base templates, reusable components, design system
- [x] Public website pages
- [x] Tests for accounts and public pages

## Phase 2: Shared SaaS infrastructure

- [ ] Organization model, setup page, organization selection
- [ ] Membership, invitations by email
- [ ] Permissions and system roles (seeded), role editor per organization
- [ ] Organization middleware and `OrganizationOwnedModel`
- [ ] Tenant-isolation test helpers
- [x] Append-only organization audit log service, filtered read-only viewer, and CSV export
- [x] In-app notifications with unread indicator, inbox, and read controls
- [ ] Email verification, password reset, password change
- [ ] Profile, photo upload with file validation
- [ ] Session list and sign-out of other sessions
- [ ] Rate limiting on sign-in, registration and password reset

## Phase 3: Nexalix Business MVP

- [x] SME business profile and branch setup
- [x] Customers: list, search, create, edit, history, export
- [x] Finance: income and expense transactions, categories, filters, export
- [x] Invoices: draft, items, discounts, explicit tax rates, numbering, statuses
- [x] Payments: partial payments, balances, overdue detection, finance ledger posting and reversal reconciliation
- [x] Invoice PDF
- [ ] Dashboard with date filters, all figures from the database
- [ ] Financial reports with PDF and CSV or Excel export
- [x] Suppliers: tenant-scoped records, history, filters, and CSV export
- [x] Inventory products, stock ledger, low-stock filters, and safe stock-out controls
- [x] Purchase orders with draft, issue, cancel, and partial stock receipt workflows
- [x] Business analytics with date filters, currency-aware summaries, and CSV export

## Phase 4: Nexalix Impact MVP

- [x] Projects: create, edit, members, objectives, status
- [x] Activities: assignment, deadlines, priority and progress
- [x] Indicators: baseline, target, periods
- [x] Results: submission, review, approval or rejection
- [ ] Dashboard, all figures from the database
- [x] Programme reports with PDF and CSV export, missing data flagged
- [x] Beneficiaries, project enrollment and consent history
- [x] Donors, grants and project budget allocations
- [x] NGO programme location records, coordinate overview, and GeoJSON export

## Phase 5: Subscriptions and integrations

- [ ] Plans and limits as data
- [ ] Subscription lifecycle: trial, activation, upgrade, downgrade,
      cancellation, expiry
- [ ] Feature and limit enforcement in services
- [ ] Renewal reminders
- [ ] Email delivery provider
- [ ] Payment provider preparation

## Phase 6: Testing and deployment

- [ ] Full permission and tenant-isolation test pass
- [ ] Integration tests for invoice-to-payment and result-approval flows
- [ ] Query review: `select_related`, `prefetch_related`, indexes, pagination
- [ ] Performance testing
- [x] Production deployment foundation, database health endpoint, static serving, and operations guide
- [ ] Production deployment, managed backups and restore rehearsal, external error reporting
