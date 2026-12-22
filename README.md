# Nexalix Technologies SaaS Platform

*Intelligent Solutions for a Digital Future.*

A modular Django monolith hosting two products on one shared multi-tenant
infrastructure:

- **Nexalix Business** - business management and intelligence for SMEs.
- **Nexalix Impact** - programme, monitoring and development management for NGOs.

Stack: Python, Django 5.2 LTS, server-rendered Django templates, Bootstrap 5,
vanilla JavaScript, Chart.js, PostgreSQL (SQLite for first local runs). No
JavaScript frontend framework is used.

## Current status: shared foundation and Nexalix Business SME operations

| Area | Status |
| --- | --- |
| Project structure, settings, environment variables | Done |
| PostgreSQL via `DATABASE_URL`, SQLite fallback | Done |
| Custom user model (email sign-in) | Done |
| Sign in, sign out, registration | Done (basic) |
| Base templates, reusable components, design system | Done |
| Public website (9 pages) | Done |
| Organization, membership, permissions and tenant isolation | Done |
| Subscription billing | Stripe Checkout and webhook activation implemented; requires Stripe keys |
| Audit log and in-app notifications | Done: tenant-scoped append-only logs and per-user alerts |
| Nexalix Business setup (SME profile and branches) | Done |
| Nexalix Business customer management | Done |
| Nexalix Business finance ledger | Done |
| Nexalix Business invoicing and payments | Done: drafts, issued invoice PDF, balances, partial payments and finance ledger posting |
| Nexalix Impact modules | Done: projects, activities, monitoring, beneficiaries, grants, reports, and mapped locations |
| Subscriptions, billing, email | Monthly plans, 10-day trials, Stripe billing and landing page enquiries implemented |
| Production deployment foundation | Done: Gunicorn, Docker, WhiteNoise, health endpoints, deployment guide |

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/. The platform admin is at `/admin/`.

## Stripe billing setup

Subscription checkout uses Stripe-hosted Checkout and keeps dashboards locked
until a signed Stripe webhook confirms a trial or paid subscription. Configure
`STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` in `.env` with Stripe test keys
for local development. Point a Stripe webhook endpoint at
`/billing/stripe/webhook/` and subscribe it to:

- `checkout.session.completed`
- `checkout.session.expired`
- `customer.subscription.created`
- `customer.subscription.updated`
- `customer.subscription.deleted`

Plan prices are monthly USD: Starter $5, Professional $10, Business $15, and
Enterprise $20. Personal accounts can choose Starter, Professional, and
Business; organization workspaces can choose all four plans. First-time
subscriptions include a 10-day trial. Apply migrations after updating the app:

```bash
python manage.py migrate
```

The public contact form stores enquiries in Django admin. To also email them,
set `NEXALIX_CONTACT_EMAIL` and configure the outgoing mail settings.

Run the tests:

```bash
python manage.py test
```

Full instructions, including PostgreSQL, are in
`documentation/07-setup-guide.md`.

Production configuration, release steps, health checks, and operations notes
are in `documentation/09-production-readiness.md`.

## Documentation

| File | Contents |
| --- | --- |
| `documentation/01-architecture.md` | Project architecture |
| `documentation/02-shared-saas-infrastructure.md` | How the shared platform works |
| `documentation/03-database-erd.md` | Entity relationship design |
| `documentation/04-model-implementation-plan.md` | Model-by-model plan |
| `documentation/05-url-routing.md` | URL structure |
| `documentation/06-template-structure.md` | Templates and components |
| `documentation/07-setup-guide.md` | Development environment setup |
| `documentation/08-backlog.md` | Phased development backlog |
| `documentation/ASSUMPTIONS.md` | Assumptions and open questions |
| `documentation/DEVELOPMENT_LOG.md` | Development log |
