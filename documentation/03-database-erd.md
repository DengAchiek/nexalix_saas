# 3. Database Entity Relationship Design

Notation: `1 --- *` is one-to-many, `1 --- 1` is one-to-one, `* --- *` is
many-to-many. Mutable records use creation and update timestamps; immutable
events use a creation timestamp. Tables marked **[org]** carry an
`organization` foreign key and are tenant-owned.

## Shared platform

```text
User 1 --- * OrganizationMembership * --- 1 Organization
                      |
                      * --- 1 Role * --- * Permission
                             |
                             * --- 0..1 Organization   (null = system role)

Organization 1 --- 0..1 BusinessProfile      (type = BUSINESS)
Organization 1 --- 0..1 NGOProfile           (type = NGO)
Organization 1 --- 1    Subscription * --- 1 Plan
Subscription 1 --- *    SubscriptionEvent
Organization 1 --- *    Integration   [org]
Organization 0..1 --- * Notification         * --- 1 User (recipient)
Organization 1 --- *    AuditEvent  [org]    * --- 0..1 User (actor)
```

## Nexalix Business (all [org])

```text
BusinessProfile 1 --- * Branch
Organization 1 --- 1 InvoiceSequence

Customer 1 --- * Invoice 1 --- * InvoiceItem * --- 0..1 Product
                    |
                    1 --- * Payment 1 --- 1 Transaction

ExpenseCategory 1 --- * Expense 1 --- 1 Transaction
Transaction                          the finance ledger (income and expense)

ProductCategory 1 --- * Product 1 --- * StockMovement
Supplier 1 --- * PurchaseOrder 1 --- * PurchaseOrderItem * --- 1 Product
```

Rules carried by the schema:

- `Customer` and its append-only `CustomerEvent` history belong to one SME
  organization. History records the actor and changed field names without
  copying old contact values.
- Customer search, detail, update and CSV export are all scoped to the
  authorized organization. CSV export omits notes and tax identifiers.
- `Transaction` stores positive decimal amounts and an explicit currency code;
  the ledger does not assume a default currency. Posted entries are immutable.
  A correction is a linked opposite entry, so the original remains intact.
- `Expense` adds an organization-local category and payee details to an expense
  `Transaction`. Branch and category selections must belong to the same SME.
- `BusinessProfile` stores SME-specific details without duplicating the
  shared `Organization` contact and registration fields. Currency and fiscal
  year settings remain optional until each business confirms them.
- `Branch` has an organization FK and business-profile FK; model validation
  prevents linking a branch to a profile from another organization. Branch
  codes and headquarters designation are unique within an organization.
- All money is `DecimalField(max_digits=14, decimal_places=2)` with a
  currency code. Floats are never used.
- `InvoiceItem` stores its own description, unit price, quantity, discount
  and optional explicit tax rate. It never reads the price from `Product`
  afterwards, so old invoices keep their historical values. Invoice customer
  and issuer contact details are snapshotted for issued documents.
- Invoice numbers are allocated from a locked, organization-local sequence
  and are unique per organization: `UniqueConstraint(organization, invoice_number)`.
- Draft invoices can be edited. Issued invoices and line items are frozen;
  overdue is derived from due date and an outstanding balance. No tax rate,
  tax jurisdiction, default currency or payment-provider behavior is assumed.
- A `Payment` and the `Transaction` it creates are written in one database
  transaction. Partial payments cannot exceed the remaining balance. Payments
  and posted ledger entries are immutable and corrected with a reversing
  transaction, not edited or deleted. Reversing a payment marks that payment
  as reversed for balance calculation and reopens the invoice as needed.
- Stock quantity changes only by adding a `StockMovement`; the product's
  quantity is updated in the same transaction.
- Purchase order receipts add an inbound stock movement and update the order's
  received quantity in one transaction. A receipt cannot exceed the remaining
  order line quantity.

## Nexalix Impact (all [org])

```text
Donor 1 --- * Grant * --- 1 Project
Project 1 --- * ProjectMember * --- 1 User
Project 1 --- * ProjectBudget
Project 1 --- * Objective 1 --- * Indicator
Project 1 --- * Activity * --- 0..1 Objective
Indicator 1 --- * IndicatorPeriod 1 --- * IndicatorResult
DataSubmission 1 --- * IndicatorResult       (submitted, reviewed, approved or rejected)
Project * --- * Beneficiary                  (through ProjectEnrollment)
Beneficiary 1 --- * BeneficiaryService
Beneficiary 1 --- * ConsentRecord
Project 1 --- * Report
Project 1 --- * ProgramLocation
```

Rules carried by the schema:

- `Indicator` has level (output, outcome, impact), unit, baseline, target,
  reporting frequency and type (quantitative or qualitative).
- `IndicatorResult` has a nullable numeric value and a text narrative, which
  covers qualitative results. Missing values stay `NULL` and are reported as
  missing, never as zero.
- Performance percentage is computed in Python. A zero or missing
  denominator returns "not available".
- Beneficiary reference is unique per organization. Only fields needed for
  programme delivery are stored.
- `ProgramLocation` stores validated latitude and longitude in decimal degrees,
  and can be linked to one project within its organization.

## Separation of domains

Business and Impact tables never reference each other. Both reference only
the shared tables (User, Organization). Financial records and programme
records therefore stay independent.

## Indexes

- `(organization, created_at)` on high-volume tables.
- `(organization, status)` on Invoice, Project, Activity.
- `(organization, transaction_date)` on Transaction.
- Unique `(organization, number)` on Invoice, `(organization, sku)` on
  Product, `(organization, reference)` on Beneficiary and Transaction,
  `(user, organization)` on OrganizationMembership.
