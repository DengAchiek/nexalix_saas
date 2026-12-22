"""Expense categories, immutable finance ledger entries, and expense details."""
from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.organizations.models import Branch, Organization


class ExpenseCategory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="expense_categories",
    )
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "organization",
                name="uniq_expense_cat_org_name_ci",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "is_active"], name="expcat_org_active_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Expense categories are only available to SMEs."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.description = self.description.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Transaction(models.Model):
    """An immutable posted income or expense ledger entry."""

    class Kind(models.TextChoices):
        INCOME = "income", "Income"
        EXPENSE = "expense", "Expense"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="finance_transactions",
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        related_name="finance_transactions",
        blank=True,
        null=True,
    )
    kind = models.CharField(max_length=8, choices=Kind.choices)
    transaction_date = models.DateField(db_index=True)
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    currency_code = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter uppercase currency code.")],
    )
    description = models.CharField(max_length=255)
    reference = models.CharField(max_length=80, blank=True)
    reversal_of = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        related_name="reversal_entry",
        blank=True,
        null=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="finance_transactions_created",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-transaction_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="transaction_amount_positive"),
            models.CheckConstraint(condition=Q(kind__in=["income", "expense"]), name="transaction_kind_valid"),
        ]
        indexes = [
            models.Index(fields=["organization", "transaction_date"], name="trans_org_date_idx"),
            models.Index(fields=["organization", "kind", "transaction_date"], name="trans_org_kind_date_idx"),
            models.Index(fields=["organization", "branch"], name="trans_org_branch_idx"),
        ]

    def clean(self):
        errors = {}
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            errors["organization"] = "Finance transactions are only available to SMEs."
        if self.organization_id and self.branch_id and self.branch.organization_id != self.organization_id:
            errors["branch"] = "The branch must belong to this organization."
        if self.reversal_of_id:
            original = self.reversal_of
            if original.organization_id != self.organization_id:
                errors["reversal_of"] = "A transaction can only reverse an entry from this organization."
            if original.reversal_of_id:
                errors["reversal_of"] = "A reversal entry cannot itself be reversed."
            if original.kind == self.kind:
                errors["kind"] = "A reversal must use the opposite transaction type."
            if original.amount != self.amount or original.currency_code != self.currency_code:
                errors["amount"] = "A reversal must match the original amount and currency."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Posted finance transactions cannot be edited. Create a reversal instead.")
        self.currency_code = self.currency_code.strip().upper()
        self.description = self.description.strip()
        self.reference = self.reference.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def signed_amount(self):
        if self.kind == self.Kind.EXPENSE:
            return -self.amount
        return self.amount

    @property
    def is_reversal(self):
        return self.reversal_of_id is not None

    def __str__(self):
        return f"{self.get_kind_display()} {self.currency_code} {self.amount} — {self.description}"


class Expense(models.Model):
    """Expense-only classification and payee details for a ledger transaction."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="finance_expenses",
    )
    transaction = models.OneToOneField(
        Transaction,
        on_delete=models.PROTECT,
        related_name="expense_details",
    )
    category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.PROTECT,
        related_name="expenses",
    )
    payee_name = models.CharField(max_length=160, blank=True)
    receipt_reference = models.CharField(max_length=80, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "category"], name="expense_org_category_idx"),
        ]

    def clean(self):
        errors = {}
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            errors["organization"] = "Expenses are only available to SMEs."
        if self.transaction_id:
            if self.transaction.organization_id != self.organization_id:
                errors["transaction"] = "The transaction must belong to this organization."
            if self.transaction.kind != Transaction.Kind.EXPENSE:
                errors["transaction"] = "Expense details require an expense transaction."
            if self.transaction.reversal_of_id:
                errors["transaction"] = "A reversal entry cannot have expense details."
        if self.category_id and self.category.organization_id != self.organization_id:
            errors["category"] = "The category must belong to this organization."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.payee_name = self.payee_name.strip()
        self.receipt_reference = self.receipt_reference.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.category.name}: {self.transaction.description}"
