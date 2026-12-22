# 1. Project Architecture

## Approach

One Django project, deployed as a single application (a modular monolith).
Every functional area is its own Django app with its own models, views,
forms, URLs, templates and tests. Apps talk to each other through models and
small service functions, never through templates.

## Layout

```text
nexalix_saas/
├── manage.py
├── requirements.txt
├── .env.example                 Environment variable template
├── config/                      Settings, root URLs, WSGI, ASGI
├── apps/
│   ├── core/                    Abstract base models, context processors (no tables)
│   ├── website/                 Public marketing pages (no tables)
│   ├── accounts/                User model, sign in, registration, profile
│   ├── organizations/           Tenants
│   ├── memberships/             User <-> organization link, invitations
│   ├── permissions/             Roles and permissions
│   ├── subscriptions/           Plans, subscriptions, feature limits
│   ├── notifications/           In-app notifications
│   ├── audit/                   Append-only audit log
│   ├── business/                Nexalix Business
│   │   ├── dashboard/  finance/  invoicing/  customers/
│   │   └── suppliers/  inventory/  analytics/
│   └── impact/                  Nexalix Impact
│       ├── dashboard/  projects/  activities/  monitoring/
│       └── beneficiaries/  reporting/  grants/  gis/
├── templates/                   base/, components/, public/, accounts/, business/, impact/, emails/
├── static/                      css/, js/, images/, icons/
├── media/                       User uploads (not in source control)
└── documentation/
```

Two apps were added to the structure in the brief:

- `apps/core` holds code every app needs (for example `TimeStampedModel`), so
  shared apps do not import from each other in circles.
- `apps/website` holds the public pages, keeping marketing content out of
  `accounts`.

## App labels

Two apps are named `dashboard`. Django requires unique labels, so every
product app carries a prefixed label: `business_finance`,
`impact_projects`, and so on. Database tables follow the label, for example
`business_invoicing_invoice`. The label is set in each app's `apps.py`.

## Layers inside an app

| File | Responsibility |
| --- | --- |
| `models.py` | Data, constraints, simple derived properties |
| `services.py` | Business rules and multi-step operations, inside transactions |
| `selectors.py` | Read queries, always scoped to an organization |
| `forms.py` | Input validation (the authoritative validation) |
| `views.py` | Permission check, call a form/service/selector, render |
| `urls.py` | Namespaced routes |
| `tests/` | Model, view, permission and tenant-isolation tests |

Templates only display values. Totals, percentages and permission decisions
are computed in Python.

## Request flow for a product page

```text
Request
  -> SecurityMiddleware, sessions, CSRF, authentication   (Django)
  -> OrganizationMiddleware                               (Phase 2)
       resolves the active organization from the URL and
       confirms the user is an active member
  -> View mixins                                          (Phase 2)
       product enabled?  role permission?  plan feature?
  -> Selector / service, always filtered by organization
  -> Template
```

## Product themes

Both products share one design system (`static/css/nexalix.css`). A product
page sets `theme-business` or `theme-impact` on `<body>`; the class changes
one CSS variable (`--nx-accent`) so Business reads blue and Impact reads
orange without duplicating styles.

## Third-party front-end libraries

Bootstrap 5.3.3, Bootstrap Icons 1.11.3 and Chart.js 4.4.4 load from the
jsDelivr CDN with Subresource Integrity hashes. Leaflet.js is added only when
the GIS module is built. If the platform must run without internet access,
download these files into `static/vendor/` and change the tags in
`templates/base/base.html` and `templates/components/_chartjs.html`.
