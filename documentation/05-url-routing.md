# 5. URL Routing Structure

Each app has its own `urls.py` with an `app_name` namespace. Templates use
`{% url 'namespace:name' %}`; paths are never typed by hand.

## Available now (Phase 1)

| Path | Name | Purpose |
| --- | --- | --- |
| `/` | `website:home` | Home |
| `/about/` | `website:about` | About |
| `/products/` | `website:products` | Products |
| `/products/business/` | `website:business` | Nexalix Business |
| `/products/impact/` | `website:impact` | Nexalix Impact |
| `/pricing/` | `website:pricing` | Pricing |
| `/contact/` | `website:contact` | Contact |
| `/privacy/` | `website:privacy` | Privacy Policy |
| `/terms/` | `website:terms` | Terms and Conditions |
| `/accounts/login/` | `accounts:login` | Sign in |
| `/accounts/logout/` | `accounts:logout` | Sign out (POST) |
| `/accounts/register/` | `accounts:register` | Register |
| `/accounts/workspace/` | `accounts:workspace` | Signed-in landing page |
| `/admin/` | `admin:index` | Platform administration |

## Shared routes

| Path | Name | Purpose |
| --- | --- | --- |
| `/notifications/` | `notifications:inbox` | Current user's notifications across active memberships |
| `/notifications/read-all/` | `notifications:mark_all_read` | Mark accessible notifications read (POST) |
| `/notifications/<id>/read/` | `notifications:mark_read` | Mark one accessible notification read (POST) |
| `/organizations/<id>/audit/` | `audit:list` | Permission-gated organization audit history |
| `/organizations/<id>/audit/export.csv` | `audit:export` | Filtered audit log export |
| `/health/live` | `health-live` | Process liveness |
| `/health/ready` | `health-ready` | Database readiness |

## Planned

Additional account and subscription routes:

```text
/accounts/verify-email/<token>/        /accounts/password-reset/...
/accounts/profile/                     /accounts/security/
/organizations/                        organization selection
/organizations/new/                    organization setup
/invitations/<token>/                  accept an invitation
/o/<org>/settings/                     organization settings
/o/<org>/members/                      members and roles
/o/<org>/subscription/                 subscription management
```

Legacy target route shape for Nexalix Business:

```text
""                         dashboard
transactions/              list, new, <id>/
invoices/                  list, new/, <id>/, <id>/edit/, <id>/pdf/, <id>/payments/new/
customers/                 list, new/, <id>/, <id>/edit/
suppliers/                 list, new/, <id>/
suppliers/purchase-orders/ list, draft creation, issue/cancel, receipt
products/                  list, new/, <id>/
inventory/                 stock levels, movements/, adjustments/new/
analytics/
settings/
```

The first delivered SME setup routes use the existing organization UUID URLs:

```text
/organizations/<organization-id>/business/                         profile
/organizations/<organization-id>/business/branches/                 branch list
/organizations/<organization-id>/business/branches/new/             add branch
/organizations/<organization-id>/business/branches/<branch-id>/edit/ edit branch
/organizations/<organization-id>/business/customers/                 customer list and search
/organizations/<organization-id>/business/customers/new/             add customer
/organizations/<organization-id>/business/customers/<customer-id>/   customer details and history
/organizations/<organization-id>/business/customers/<customer-id>/edit/ edit customer
/organizations/<organization-id>/business/customers/export.csv       filtered CSV export
/organizations/<organization-id>/business/finance/                   finance ledger
/organizations/<organization-id>/business/finance/new/               record income or expense
/organizations/<organization-id>/business/finance/categories/        expense categories
/organizations/<organization-id>/business/finance/export.csv         filtered CSV export
/organizations/<organization-id>/business/finance/<transaction-id>/  transaction details and reversal
/organizations/<organization-id>/business/invoices/                   invoice list and filters
/organizations/<organization-id>/business/invoices/new/               create an invoice draft
/organizations/<organization-id>/business/invoices/<invoice-id>/      invoice details and payment history
/organizations/<organization-id>/business/invoices/<invoice-id>/edit/ edit an invoice draft
/organizations/<organization-id>/business/invoices/<invoice-id>/issue/ issue a draft (POST)
/organizations/<organization-id>/business/invoices/<invoice-id>/payments/new/ record a payment
/organizations/<organization-id>/business/invoices/<invoice-id>/pdf/ download invoice PDF
/organizations/<organization-id>/business/suppliers/purchase-orders/ purchase order list and receiving workflow
/organizations/<organization-id>/business/analytics/                 date-filtered analytics and exports
```

Each route confirms active membership and SME organization type. Profile and
branch routes require organization update permission; customer routes require
their corresponding customer view, create or update permission. Invoice routes
use the invoicing view, create or update permission; posting a payment also
creates the corresponding income transaction in finance.

Current Nexalix Impact modules use organization UUID paths:

```text
""                         dashboard
projects/                  list, new/, <id>/, <id>/edit/
activities/                list, new/, <id>/
indicators/                list, new/, <id>/, <id>/results/
submissions/               list, <id>/review/
beneficiaries/             list, new/, <id>/
reports/                   list, new/, <id>/pdf/
locations/                 coordinate overview, CRUD, GeoJSON export
settings/
```

Implemented tenant views resolve the UUID through the authenticated user's
active organization memberships and enforce the module permission before
reading or changing organization data.
