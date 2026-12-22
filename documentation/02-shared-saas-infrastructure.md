# 2. Shared SaaS Infrastructure

Both products sit on the same accounts, organizations, permissions,
subscriptions, notifications and audit log. Items marked *(Phase 1)* exist
now; everything else is the design for the phase shown.

## Multi-tenancy model

Shared database, shared schema. Every tenant-owned row carries an
`organization` foreign key. This is the simplest model to operate, works on
any PostgreSQL host and lets one user belong to several organizations.

Isolation is enforced in three places, so one mistake cannot leak data:

1. **Middleware** resolves the active organization from the URL
   (`/o/<organization-slug>/...`) and returns 404 unless the signed-in user
   has an active membership. The slug in the URL is never trusted on its own.
2. **Abstract model** `OrganizationOwnedModel` (in `apps/core`) adds the
   `organization` foreign key and a manager method
   `for_organization(organization)`. Views and selectors use only that
   method; `Model.objects.all()` is not used in product code.
3. **Tests**: each module ships tenant-isolation tests that create two
   organizations and assert that a member of one receives 404 when reading,
   editing or deleting the other's records.

Foreign keys chosen in forms (customer on an invoice, project on an
activity) have their querysets limited to the active organization, so a
posted ID from another tenant fails validation.

## Authentication and users

- *(Phase 1)* Custom `User` model signing in by email. It is created now
  because Django cannot change `AUTH_USER_MODEL` safely later.
- *(Phase 1)* Sign in, sign out (POST only) and registration with Django's
  password validators (minimum 10 characters).
- (Phase 2) Email verification, password reset, password change, profile and
  photo, session list with sign-out of other sessions, rate limiting on
  sign-in, registration and password reset.

## Organizations and membership

- `Organization` has a type: `BUSINESS` or `NGO`. The type decides which
  product opens: Nexalix Business or Nexalix Impact.
- `OrganizationMembership` links a user to an organization with a role and a
  status (invited, active, suspended). A user may hold memberships in many
  organizations and switches between them on the organization selection page.
- Invitations are memberships with a signed, expiring token sent by email.

## Roles and permissions

- `Permission` is a code such as `business.invoice.create` or
  `impact.indicator.approve`, tagged with its product.
- `Role` groups permissions. System roles (the twelve in the brief) are
  seeded by a data migration. An organization can copy a system role and
  adjust it, which makes permissions configurable per organization and
  product.
- Views declare the permission they need
  (`required_permission = "business.invoice.create"`). A mixin checks it
  against the member's role. Templates receive a prepared set of allowed
  actions and only decide what to show.
- Super Administrator is Django's `is_superuser` and is platform staff, not
  a member of customer organizations.

## Subscriptions

- `Plan` stores limits and features as data: maximum users, storage,
  feature codes. Plans: Free trial, Starter, Professional, Business,
  Enterprise.
- `Subscription` belongs to one organization, with billing cycle (monthly or
  annual), status and period dates. Every change writes a
  `SubscriptionEvent` row, which is the subscription history.
- Enforcement is in Python: `subscriptions.services.require_feature()` and
  `check_limit()` are called by views and services. Templates never decide
  what a plan allows.
- A scheduled management command marks expired subscriptions and creates
  renewal reminders.

## Notifications

`Notification` rows are addressed to a user, optionally within an organization,
with kind, title, body, a validated local link, and read timestamp. Inbox and
topbar queries include only global notifications and organizations the user
currently belongs to. `notifications.services.notify_user()` and
`notify_users()` create targeted in-app alerts. Email and SMS delivery remain
separate follow-up channels.

## Audit log

`AuditEvent` records the actor, organization, action, affected resource ID,
summary, safe operational metadata, optional request source, and time. Rows are
written through `audit.services.record_audit_event()`. The model refuses
updates and deletes, and the organization viewer and export require the
`platform.audit.view` permission.

## Security baseline *(Phase 1)*

- Secrets and credentials only in environment variables.
- CSRF protection, HTTP-only session cookie, clickjacking and content-type
  protections on.
- With `DJANGO_DEBUG=False`: HTTPS redirect, secure cookies, HSTS, explicit
  allowed hosts. The app refuses to start without `DJANGO_SECRET_KEY`.
