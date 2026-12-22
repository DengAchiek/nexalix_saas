"""Tenant-scoped invoices, line items, invoice numbering and payments."""
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from apps.business.customers.models import Customer
from apps.business.finance.models import Transaction
from apps.organizations.models import Branch, Organization


class InvoiceSequence(models.Model):
    """A per-organization counter allocated while holding a row lock."""

    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, primary_key=True,
        related_name="invoice_sequence",
    )
    next_number = models.PositiveBigIntegerField(default=1)

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Invoice numbering is only available to SMEs."})


class Invoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PARTIALLY_PAID = "partially_paid", "Partially paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="business_invoices"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="invoices"
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.SET_NULL, blank=True, null=True, related_name="invoices"
    )
    invoice_number = models.CharField(max_length=32)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True)
    currency_code = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter uppercase currency code.")],
    )
    issue_date = models.DateField(blank=True, null=True)
    due_date = models.DateField()
    customer_name = models.CharField(max_length=200)
    customer_email = models.EmailField(blank=True)
    customer_phone = models.CharField(max_length=32, blank=True)
    customer_billing_address = models.CharField(max_length=255, blank=True)
    customer_city = models.CharField(max_length=100, blank=True)
    customer_country = models.CharField(max_length=100, blank=True)
    issuer_name = models.CharField(max_length=200, blank=True)
    issuer_email = models.EmailField(blank=True)
    issuer_phone = models.CharField(max_length=32, blank=True)
    issuer_address = models.CharField(max_length=255, blank=True)
    issuer_tax_identifier = models.CharField(max_length=80, blank=True)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    discount_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="business_invoices_created",
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="business_invoices_issued",
    )
    issued_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "invoice_number"], name="uniq_invoice_org_number"),
            models.CheckConstraint(condition=Q(subtotal__gte=0), name="invoice_subtotal_nonnegative"),
            models.CheckConstraint(condition=Q(discount_total__gte=0), name="invoice_discount_nonnegative"),
            models.CheckConstraint(condition=Q(tax_total__gte=0), name="invoice_tax_nonnegative"),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="invoice_total_nonnegative"),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "due_date"], name="inv_org_status_due_idx"),
            models.Index(fields=["organization", "customer", "created_at"], name="inv_org_customer_idx"),
        ]

    def clean(self):
        errors = {}
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            errors["organization"] = "Invoices are only available to SMEs."
        if self.customer_id and self.organization_id and self.customer.organization_id != self.organization_id:
            errors["customer"] = "The customer must belong to this organization."
        if self.branch_id and self.organization_id and self.branch.organization_id != self.organization_id:
            errors["branch"] = "The branch must belong to this organization."
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values("organization_id", "status").first()
            if original:
                if original["organization_id"] != self.organization_id:
                    errors["organization"] = "An invoice cannot be moved to another organization."
                if original["status"] != self.Status.DRAFT:
                    errors["status"] = "Issued invoices cannot be edited."
                elif self.status not in {self.Status.DRAFT, self.Status.ISSUED}:
                    errors["status"] = "Use the payment workflow to change invoice status."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.currency_code = self.currency_code.strip().upper()
        self.invoice_number = self.invoice_number.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def total_paid(self):
        return self.payments.filter(reversal_transaction__isnull=True).aggregate(
            total=models.Sum("amount")
        )["total"] or Decimal("0.00")

    @property
    def balance_due(self):
        return max(Decimal("0.00"), self.total_amount - self.total_paid)

    @property
    def display_status(self):
        from django.utils import timezone

        if self.status in {self.Status.ISSUED, self.Status.PARTIALLY_PAID} and self.due_date < timezone.localdate() and self.balance_due > 0:
            return "Overdue"
        return self.get_status_display()

    def delete(self, *args, **kwargs):
        if self.status != self.Status.DRAFT:
            raise ValidationError("Only draft invoices can be deleted.")
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.invoice_number} — {self.customer_name}"


class InvoiceItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=0)
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unit_price = models.DecimalField(
        max_digits=14, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    discount_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, blank=True, null=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "position"], name="uniq_invoice_item_position"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="invoice_item_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="invoice_item_price_nonnegative"),
            models.CheckConstraint(condition=Q(discount_rate__gte=0, discount_rate__lte=100), name="invoice_item_discount_range"),
            models.CheckConstraint(condition=Q(tax_rate__isnull=True) | Q(tax_rate__gte=0, tax_rate__lte=100), name="invoice_item_tax_range"),
        ]

    def clean(self):
        errors = {}
        if self.discount_rate is not None and self.discount_rate > 100:
            errors["discount_rate"] = "Discount must be between 0 and 100 percent."
        if self.tax_rate is not None and self.tax_rate > 100:
            errors["tax_rate"] = "Tax rate must be between 0 and 100 percent."
        if self.invoice_id and self.pk and type(self).objects.filter(pk=self.pk).exists():
            original_invoice_id = type(self).objects.filter(pk=self.pk).values_list("invoice_id", flat=True).first()
            if original_invoice_id != self.invoice_id:
                errors["invoice"] = "An invoice item cannot be moved between invoices."
            if self.invoice.status != Invoice.Status.DRAFT:
                errors["invoice"] = "Items on issued invoices cannot be edited."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.description = self.description.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.invoice.status != Invoice.Status.DRAFT:
            raise ValidationError("Items on issued invoices cannot be deleted.")
        return super().delete(*args, **kwargs)

    @property
    def line_subtotal(self):
        return self.quantity * self.unit_price

    @property
    def line_total(self):
        subtotal = self.line_subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        discount = (subtotal * self.discount_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax = ((subtotal - discount) * self.tax_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if self.tax_rate is not None else Decimal("0.00")
        return subtotal - discount + tax


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        MOBILE_MONEY = "mobile_money", "Mobile money"
        CARD = "card", "Card"
        CHEQUE = "cheque", "Cheque"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="invoice_payments"
    )
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    transaction = models.OneToOneField(
        Transaction, on_delete=models.PROTECT, related_name="invoice_payment"
    )
    reversal_transaction = models.OneToOneField(
        Transaction, on_delete=models.PROTECT, related_name="reversed_invoice_payment",
        blank=True, null=True,
    )
    amount = models.DecimalField(
        max_digits=14, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    currency_code = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter uppercase currency code.")],
    )
    payment_date = models.DateField()
    method = models.CharField(max_length=16, choices=Method.choices)
    reference = models.CharField(max_length=80, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="invoice_payments_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="invoice_payment_amount_positive"),
        ]
        indexes = [models.Index(fields=["organization", "payment_date"], name="payment_org_date_idx")]

    def clean(self):
        errors = {}
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            errors["organization"] = "Payments are only available to SMEs."
        if self.invoice_id:
            if self.invoice.organization_id != self.organization_id:
                errors["invoice"] = "The invoice must belong to this organization."
            if self.currency_code and self.currency_code.upper() != self.invoice.currency_code:
                errors["currency_code"] = "Payment currency must match the invoice currency."
            if self.invoice.status not in {Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID}:
                errors["invoice"] = "Payments require an issued invoice with an outstanding balance."
            elif self.amount and self.amount > self.invoice.balance_due:
                errors["amount"] = "Payment cannot exceed the remaining invoice balance."
        if self.transaction_id:
            if self.transaction.organization_id != self.organization_id:
                errors["transaction"] = "The transaction must belong to this organization."
            if self.transaction.kind != Transaction.Kind.INCOME:
                errors["transaction"] = "Payments must link to an income transaction."
            if self.transaction.amount != self.amount or self.transaction.currency_code != self.currency_code:
                errors["transaction"] = "The transaction amount and currency must match the payment."
        if self.reversal_transaction_id:
            reversal = self.reversal_transaction
            if reversal.organization_id != self.organization_id:
                errors["reversal_transaction"] = "The reversal must belong to this organization."
            if reversal.reversal_of_id != self.transaction_id:
                errors["reversal_transaction"] = "The reversal must reverse this payment's finance transaction."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Payments cannot be edited after posting.")
        self.currency_code = self.currency_code.strip().upper()
        self.reference = self.reference.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Payments cannot be deleted. Correct them with a finance reversal.")

    def __str__(self):
        return f"{self.currency_code} {self.amount} — {self.invoice.invoice_number}"
