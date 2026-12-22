# 6. Template Structure

## Inheritance

```text
base/base.html            <html>, CSS, JavaScript, blocks
├── base/public.html      navbar + messages + footer      (public website)
├── base/auth.html        split sign-in layout            (login, register)
└── base/app.html         sidebar + top bar + messages    (signed-in pages)
```

Blocks in `base/base.html`: `title`, `meta_description`, `extra_css`,
`body_class`, `body`, `extra_js`. Child layouts add a `content` block.

## Reusable components (`templates/components/`)

| File | Use |
| --- | --- |
| `_navbar.html` | Public navigation |
| `_footer.html` | Public footer |
| `_sidebar.html` | Application navigation |
| `_topbar.html` | Application top bar with the user menu |
| `_messages.html` | Success and error messages |
| `_page_header.html` | Page title and subtitle |
| `_stat_card.html` | Dashboard figure |
| `_empty_state.html` | "Nothing here yet" panel |
| `_form_field.html` | Label, input, help text, errors |
| `_confirm_modal.html` | Confirmation for destructive actions |
| `_chartjs.html` | Loads Chart.js on pages that need it |
| `_lucide_icon.html` | Inline Lucide-style SVG icons for the signed-in application shell |

Include with parameters:

```django
{% include "components/_stat_card.html" with label="Outstanding invoices" value=outstanding_total icon="bi-receipt" %}
```

Confirmation dialogs need no extra JavaScript:

```django
<form method="post" action="..." data-confirm="Delete this customer?">
```

## Folders

| Folder | Contents |
| --- | --- |
| `templates/public/` | Home, About, Products, Business, Impact, Pricing, Contact, Privacy, Terms |
| `templates/accounts/` | Login, Register, permission-scoped Workspace overview |
| `templates/business/` | SME profile, branches, customer, finance and invoicing pages; one sub-folder per module |
| `templates/impact/` | One sub-folder per Impact module (Phase 4) |
| `templates/emails/` | Email templates (Phase 2 onwards) |

## Rules

- Templates display; they do not calculate. Totals and percentages arrive
  ready from the view.
- Navigation lists only pages that exist. A link is added to the sidebar in
  the same change that adds its page. Future modules without a working route
  appear disabled and are labeled as unavailable.
- The signed-in shell uses a responsive, collapsible navy sidebar. The
  desktop collapsed preference is stored in the browser; mobile navigation
  opens as an accessible drawer.
- Workspace overview metrics, organization search, team counts, subscription
  details and recent invoice events are scoped by membership and the matching
  organization permission.
- Dashboard values always come from database queries in the view.
- Product pages set `{% block body_class %}theme-business{% endblock %}` or
  `theme-impact`.
