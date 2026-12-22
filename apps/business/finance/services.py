"""Transactional finance writes and ledger reversal operations."""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.services import record_audit_event
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .models import Expense, ExpenseCategory, Transaction


@transaction.atomic
def create_expense_category(organization, name, description, actor, is_active=True):
    if organization.organization_type != Organization.Type.SME:
        raise ValidationError("Expense categories are only available to SMEs.")
    if not user_has_organization_permission(actor, organization, "business.finance.create"):
        raise PermissionDenied
    try:
        return ExpenseCategory.objects.create(
            organization=organization,
            name=name,
            description=description,
            is_active=is_active,
        )
    except IntegrityError as error:
        raise ValidationError({"name": "A category with this name already exists."}) from error


@transaction.atomic
def create_transaction(organization, values, actor):
    """Create a posted income/expense entry and its expense details atomically."""
    if organization.organization_type != Organization.Type.SME:
        raise ValidationError("Finance transactions are only available to SMEs.")
    if not user_has_organization_permission(actor, organization, "business.finance.create"):
        raise PermissionDenied

    branch = values.get("branch")
    if branch and branch.organization_id != organization.pk:
        raise ValidationError({"branch": "The branch must belong to this organization."})

    kind = values["kind"]
    category = values.get("expense_category")
    if kind == Transaction.Kind.EXPENSE:
        if category is None:
            raise ValidationError({"expense_category": "Choose an expense category."})
        if category.organization_id != organization.pk or not category.is_active:
            raise ValidationError({"expense_category": "Choose an active category from this organization."})
    elif category is not None:
        raise ValidationError({"expense_category": "Only expense transactions can have an expense category."})

    transaction_entry = Transaction.objects.create(
        organization=organization,
        branch=branch,
        kind=kind,
        transaction_date=values["transaction_date"],
        amount=values["amount"],
        currency_code=values["currency_code"],
        description=values["description"],
        reference=values.get("reference", ""),
        created_by=actor,
    )
    record_audit_event(
        organization=organization, actor=actor, action="finance.transaction.created",
        resource_type="finance.transaction", resource_id=transaction_entry.pk,
        summary="Finance transaction recorded",
        metadata={"kind": kind, "currency": transaction_entry.currency_code},
    )
    if kind == Transaction.Kind.EXPENSE:
        Expense.objects.create(
            organization=organization,
            transaction=transaction_entry,
            category=category,
            payee_name=values.get("payee_name", ""),
            receipt_reference=values.get("receipt_reference", ""),
            notes=values.get("notes", ""),
        )
    return transaction_entry


@transaction.atomic
def reverse_transaction(transaction_entry, actor):
    """Post an opposite ledger entry; never change the original amount or type."""
    if not user_has_organization_permission(
        actor, transaction_entry.organization, "business.finance.update"
    ):
        raise PermissionDenied

    original = Transaction.objects.select_for_update().get(
        pk=transaction_entry.pk,
        organization=transaction_entry.organization,
    )
    if original.reversal_of_id:
        raise ValidationError("A reversal entry cannot itself be reversed.")
    if Transaction.objects.filter(reversal_of=original).exists():
        raise ValidationError("This transaction has already been reversed.")

    # Invoice payments have an immutable Payment record alongside the ledger
    # entry. Keep its reversal link and invoice balance in sync with the ledger.
    from apps.business.invoicing.models import Invoice, Payment

    try:
        payment = Payment.objects.select_for_update().select_related("invoice").get(transaction=original)
    except Payment.DoesNotExist:
        payment = None

    reversed_kind = (
        Transaction.Kind.EXPENSE
        if original.kind == Transaction.Kind.INCOME
        else Transaction.Kind.INCOME
    )
    reversal = Transaction.objects.create(
        organization=original.organization,
        branch=original.branch,
        kind=reversed_kind,
        transaction_date=timezone.localdate(),
        amount=original.amount,
        currency_code=original.currency_code,
        description=f"Reversal of: {original.description}"[:255],
        reversal_of=original,
        created_by=actor,
    )
    if payment:
        Payment.objects.filter(pk=payment.pk, reversal_transaction__isnull=True).update(
            reversal_transaction=reversal
        )
        invoice = Invoice.objects.select_for_update().get(
            pk=payment.invoice_id, organization=original.organization
        )
        paid_total = Payment.objects.filter(
            invoice=invoice, reversal_transaction__isnull=True
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        if paid_total >= invoice.total_amount:
            invoice_status = Invoice.Status.PAID
        elif paid_total > 0:
            invoice_status = Invoice.Status.PARTIALLY_PAID
        else:
            invoice_status = Invoice.Status.ISSUED
        Invoice.objects.filter(pk=invoice.pk).update(
            status=invoice_status, updated_at=timezone.now()
        )
        record_audit_event(
            organization=original.organization, actor=actor, action="invoicing.payment.reversed",
            resource_type="invoicing.payment", resource_id=payment.pk,
            summary=f"Payment for invoice {invoice.invoice_number} reversed",
            metadata={"currency": payment.currency_code},
        )
    record_audit_event(
        organization=original.organization, actor=actor, action="finance.transaction.reversed",
        resource_type="finance.transaction", resource_id=original.pk,
        summary="Finance transaction reversed",
        metadata={"kind": original.kind, "currency": original.currency_code},
    )
    return reversal
