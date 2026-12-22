"""Permission checked invoice and payment workflows."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.audit.services import record_audit_event
from apps.notifications.services import notify_users
from apps.business.finance.models import Transaction
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .models import Invoice, InvoiceItem, InvoiceSequence, Payment

CENT = Decimal("0.01")


def _money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _check_sme_permission(organization, actor, code):
    if organization.organization_type != Organization.Type.SME:
        raise ValidationError("Invoicing is only available to SMEs.")
    if not user_has_organization_permission(actor, organization, code):
        raise PermissionDenied


def _allocate_invoice_number(organization):
    sequence, _created = InvoiceSequence.objects.get_or_create(organization=organization)
    sequence = InvoiceSequence.objects.select_for_update().get(organization=organization)
    number = sequence.next_number
    sequence.next_number = number + 1
    sequence.save(update_fields=["next_number"])
    return f"{number:06d}"


def _snapshot_customer(invoice, customer):
    invoice.customer = customer
    invoice.customer_name = customer.name
    invoice.customer_email = customer.email
    invoice.customer_phone = customer.phone_number
    invoice.customer_billing_address = customer.billing_address
    invoice.customer_city = customer.city
    invoice.customer_country = customer.country


def _refresh_totals(invoice):
    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    for item in invoice.items.all():
        line_subtotal = _money(item.quantity * item.unit_price)
        discount = _money(line_subtotal * item.discount_rate / Decimal("100"))
        taxable = line_subtotal - discount
        tax = _money(taxable * item.tax_rate / Decimal("100")) if item.tax_rate is not None else Decimal("0.00")
        subtotal += line_subtotal
        discount_total += discount
        tax_total += tax
    invoice.subtotal = _money(subtotal)
    invoice.discount_total = _money(discount_total)
    invoice.tax_total = _money(tax_total)
    invoice.total_amount = _money(subtotal - discount_total + tax_total)
    invoice.save(update_fields=["subtotal", "discount_total", "tax_total", "total_amount", "updated_at"])


def _replace_items(invoice, item_values):
    invoice.items.all().delete()
    for position, values in enumerate(item_values):
        if not values.get("description"):
            continue
        InvoiceItem.objects.create(invoice=invoice, position=position, **values)
    if not invoice.items.exists():
        raise ValidationError({"items": "Add at least one invoice item."})
    _refresh_totals(invoice)


@transaction.atomic
def create_invoice(organization, values, item_values, actor):
    _check_sme_permission(organization, actor, "business.invoicing.create")
    customer = values["customer"]
    if customer.organization_id != organization.pk:
        raise ValidationError({"customer": "Choose a customer from this organization."})
    if customer.status != customer.Status.ACTIVE:
        raise ValidationError({"customer": "Choose an active customer."})
    branch = values.get("branch")
    if branch and branch.organization_id != organization.pk:
        raise ValidationError({"branch": "Choose a branch from this organization."})
    number = _allocate_invoice_number(organization)
    invoice = Invoice(
        organization=organization,
        invoice_number=number,
        branch=branch,
        currency_code=values["currency_code"],
        due_date=values["due_date"],
        notes=values.get("notes", ""),
        created_by=actor,
    )
    _snapshot_customer(invoice, customer)
    invoice.save()
    _replace_items(invoice, item_values)
    record_audit_event(
        organization=organization, actor=actor, action="invoicing.invoice.created",
        resource_type="invoicing.invoice", resource_id=invoice.pk,
        summary=f"Invoice {invoice.invoice_number} draft created",
        metadata={"currency": invoice.currency_code},
    )
    return invoice


@transaction.atomic
def update_invoice_draft(invoice_id, organization, values, item_values, actor):
    _check_sme_permission(organization, actor, "business.invoicing.update")
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id, organization=organization)
    if invoice.status != Invoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be edited.")
    customer = values["customer"]
    if customer.organization_id != organization.pk:
        raise ValidationError({"customer": "Choose a customer from this organization."})
    if customer.status != customer.Status.ACTIVE:
        raise ValidationError({"customer": "Choose an active customer."})
    branch = values.get("branch")
    if branch and branch.organization_id != organization.pk:
        raise ValidationError({"branch": "Choose a branch from this organization."})
    invoice.branch = branch
    invoice.currency_code = values["currency_code"]
    invoice.due_date = values["due_date"]
    invoice.notes = values.get("notes", "")
    _snapshot_customer(invoice, customer)
    invoice.save()
    _replace_items(invoice, item_values)
    record_audit_event(
        organization=organization, actor=actor, action="invoicing.invoice.updated",
        resource_type="invoicing.invoice", resource_id=invoice.pk,
        summary=f"Draft invoice {invoice.invoice_number} updated",
        metadata={"currency": invoice.currency_code},
    )
    return invoice


@transaction.atomic
def issue_invoice(invoice_id, organization, actor):
    _check_sme_permission(organization, actor, "business.invoicing.update")
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id, organization=organization)
    if invoice.status != Invoice.Status.DRAFT:
        raise ValidationError("Only draft invoices can be issued.")
    if not invoice.items.exists():
        raise ValidationError("Add at least one item before issuing this invoice.")
    _refresh_totals(invoice)
    if invoice.total_amount <= 0:
        raise ValidationError("The invoice total must be greater than zero before issuing.")
    profile = getattr(organization, "business_profile", None)
    invoice.issuer_name = (profile.trading_name if profile and profile.trading_name else organization.name)
    invoice.issuer_email = organization.email
    invoice.issuer_phone = organization.phone_number
    invoice.issuer_address = organization.physical_address
    invoice.issuer_tax_identifier = profile.tax_identifier if profile else ""
    invoice.status = Invoice.Status.ISSUED
    invoice.issue_date = timezone.localdate()
    invoice.issued_at = timezone.now()
    invoice.issued_by = actor
    invoice.save()
    record_audit_event(
        organization=organization, actor=actor, action="invoicing.invoice.issued",
        resource_type="invoicing.invoice", resource_id=invoice.pk,
        summary=f"Invoice {invoice.invoice_number} issued",
        metadata={"currency": invoice.currency_code, "amount": invoice.total_amount},
    )
    return invoice


@transaction.atomic
def record_payment(invoice_id, organization, values, actor):
    _check_sme_permission(organization, actor, "business.invoicing.create")
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id, organization=organization)
    if invoice.status not in {Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID}:
        raise ValidationError("Payments can only be recorded against issued invoices with a balance due.")
    amount = _money(values["amount"])
    balance = invoice.balance_due
    if amount <= 0:
        raise ValidationError({"amount": "Payment must be greater than zero."})
    if amount > balance:
        raise ValidationError({"amount": f"Payment cannot exceed the remaining balance of {invoice.currency_code} {balance:.2f}."})
    payment_date = values.get("payment_date") or timezone.localdate()
    reference = values.get("reference", "")
    transaction_entry = Transaction.objects.create(
        organization=organization,
        branch=invoice.branch,
        kind=Transaction.Kind.INCOME,
        transaction_date=payment_date,
        amount=amount,
        currency_code=invoice.currency_code,
        description=f"Payment for invoice {invoice.invoice_number}",
        reference=reference or invoice.invoice_number,
        created_by=actor,
    )
    payment = Payment.objects.create(
        organization=organization,
        invoice=invoice,
        transaction=transaction_entry,
        amount=amount,
        currency_code=invoice.currency_code,
        payment_date=payment_date,
        method=values["method"],
        reference=reference,
        notes=values.get("notes", ""),
        created_by=actor,
    )
    new_balance = balance - amount
    new_status = Invoice.Status.PAID if new_balance == 0 else Invoice.Status.PARTIALLY_PAID
    Invoice.objects.filter(pk=invoice.pk, organization=organization).update(
        status=new_status, updated_at=timezone.now()
    )
    invoice.status = new_status
    record_audit_event(
        organization=organization, actor=actor, action="invoicing.payment.recorded",
        resource_type="invoicing.payment", resource_id=payment.pk,
        summary=f"Payment recorded for invoice {invoice.invoice_number}",
        metadata={"currency": payment.currency_code, "amount": payment.amount},
    )
    recipients = [user for user in (invoice.created_by, invoice.issued_by) if user is not None]
    notify_users(
        recipients=recipients, organization=organization, actor=actor,
        kind="invoicing.payment.recorded", title="Payment received",
        body=f"A payment was recorded for invoice {invoice.invoice_number}.",
        link=reverse("business_invoicing:detail", kwargs={
            "organization_id": organization.pk, "invoice_id": invoice.pk,
        }),
    )
    return payment
