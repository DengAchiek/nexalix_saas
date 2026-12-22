# Assumptions and Open Questions

## Assumptions made in Phase 1

1. **Sign-in by email.** Users sign in with an email address and have no
   separate username.
2. **Shared-schema multi-tenancy.** All organizations share one database,
   separated by an `organization` foreign key (see document 2).
3. **One product per organization.** An organization's type (Business or
   NGO) decides which product it uses. An entity needing both would create
   two organizations.
4. **Two extra apps**, `core` and `website`, were added to the structure in
   the brief (see document 1).
5. **Front-end libraries load from a CDN** with integrity hashes.
6. **Registration signs the user in immediately.** Email verification is a
   Phase 2 item; until then an address is not proven to belong to the user.
7. **Django 5.2 LTS** is the framework version.

## Information needed from Nexalix

| Item | Where it is used | Current state |
| --- | --- | --- |
| Plan prices, user limits, storage limits | Pricing page, Phase 5 | Pricing page shows plan names only |
| Contact email, telephone, address | Contact page | Read from `.env`; page says details are not published while empty |
| Privacy Policy text | `/privacy/` | Page states the policy is being prepared |
| Terms and Conditions text | `/terms/` | Page states the terms are being prepared |
| Company logo files | Navbar, emails, invoices | A simple "N" mark drawn in CSS stands in |
| Default currency, tax rules and countries of operation | Invoicing (Phase 3) | Not decided |
| Data protection law that applies to beneficiary data | Impact beneficiaries | Not decided |
| Email provider and payment provider | Phase 5 | Not decided |

## Open design questions

- Should one organization be able to enable both products?
- Should "Request a demo" become a form that stores enquiries and notifies
  the sales team? It currently opens the Contact page.
- Are Business and Impact sold as separate subscriptions or one?
