# 4. Model-by-Model Implementation Plan

Models are built in this order, because each group depends on the one
before. One module is finished, migrated and tested before the next starts.

## Phase 1 (done)

| Model | App | Notes |
| --- | --- | --- |
| `TimeStampedModel` (abstract) | core | `created_at`, `updated_at` |
| `User` | accounts | Email sign-in, no username |

## Phase 2: shared infrastructure

| # | Model | App | Key fields | Depends on |
| --- | --- | --- | --- | --- |
| 1 | `OrganizationOwnedModel` (abstract) | core | organization FK, `for_organization()` manager | Organization |
| 2 | `Organization` | organizations | name, slug, type, registration number, email, telephone, address, country, currency, website, logo | - |
| 3 | `Permission` | permissions | code, name, product | - |
| 4 | `Role` | permissions | name, organization (nullable), is_system, permissions M2M | Permission, Organization |
| 5 | `OrganizationMembership` | memberships | user, organization, role, status, invited_by, invitation token and expiry | User, Organization, Role |
| 6 | `AuditEvent` | audit | actor, organization, action, resource, summary, safe metadata, request context | User, Organization (implemented) |
| 7 | `Notification` | notifications | recipient, organization, actor, type, title, body, local link, read_at | User, Organization (implemented) |
| 8 | User additions | accounts | photo, email_verified_at, telephone | - |

## Phase 3: Nexalix Business MVP

| # | Model | App | Depends on / status |
| --- | --- | --- | --- |
| 9 | `BusinessProfile`, `Branch` | organizations | Organization (done: SME profile and tenant-scoped branches) |
| 10 | `Customer`, `CustomerEvent` | business.customers | Organization (done: CRUD, tenant search, history and CSV export) |
| 11 | `ExpenseCategory`, `Expense`, `Transaction` | business.finance | Organization (done: income/expense ledger, categories, filters, export and reversals) |
| 12 | `Invoice`, `InvoiceItem` | business.invoicing | Customer (done: tenant invoice numbering, snapshots, drafts, line calculations, issue/freeze, overdue status and PDF) |
| 13 | `Payment` | business.invoicing | Invoice, Transaction (done: partial/full payment, balance checks, atomic income ledger posting and reversal reconciliation) |

Implemented after the MVP: `ProductCategory`, `Product`, `StockMovement`
(business.inventory); `Supplier`, `PurchaseOrder`, `PurchaseOrderItem`
(business.suppliers). `InvoiceItem.product` remains an optional follow-up.

## Phase 4: Nexalix Impact MVP

| # | Model | App | Depends on |
| --- | --- | --- | --- |
| 14 | `NGOProfile` | organizations | Organization |
| 15 | `Project`, `ProjectMember`, `Objective` | impact.projects | Organization, User |
| 16 | `Activity` | impact.activities | Project |
| 17 | `Indicator`, `IndicatorPeriod` | impact.monitoring | Objective |
| 18 | `DataSubmission`, `IndicatorResult` | impact.monitoring | IndicatorPeriod |
| 19 | `Report` | impact.reporting | Project (implemented: immutable report snapshots and PDF/CSV exports) |

Implemented after the MVP: `Beneficiary`, `ProjectEnrollment`,
`ConsentRecord` (impact.beneficiaries); `Donor`, `Grant`, `ProjectBudget`
(impact.grants); `ProgramLocation` (impact.gis).

## Phase 5

| # | Model | App |
| --- | --- | --- |
| 20 | `Plan` | subscriptions |
| 21 | `Subscription`, `SubscriptionEvent` | subscriptions |
| 22 | `Integration` | organizations |

## Definition of done for each model

1. Fields, constraints and indexes written, with `organization` where
   tenant-owned.
2. Migration generated and applied.
3. Admin registration for platform staff.
4. Model tests (constraints, calculations) and tenant-isolation tests.
5. Entry added to `documentation/DEVELOPMENT_LOG.md`.
