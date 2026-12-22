"""SME supplier records and append-only change history."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.core.validators import MinValueValidator, RegexValidator
from decimal import Decimal
from django.utils import timezone

from apps.organizations.models import Organization


class Supplier(models.Model):
    class SupplierType(models.TextChoices):
        BUSINESS = "business", "Business"
        INDIVIDUAL = "individual", "Individual"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="business_suppliers"
    )
    name = models.CharField(max_length=200)
    supplier_type = models.CharField(max_length=12, choices=SupplierType.choices, default=SupplierType.BUSINESS)
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    category = models.CharField(max_length=100, blank=True)
    tax_identifier = models.CharField(max_length=80, blank=True)
    website = models.URLField(blank=True)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, blank=True)
    payment_terms = models.CharField(max_length=150, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=["active", "inactive"]), name="supplier_status_valid"),
            models.UniqueConstraint(fields=["organization", "name"], name="supplier_org_name_uniq"),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="supplier_org_status_idx"),
            models.Index(fields=["organization", "name"], name="supplier_org_name_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Suppliers are available to SME organizations."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "A supplier cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        for name in (
            "name", "phone_number", "category", "tax_identifier", "website",
            "address", "city", "country", "payment_terms", "notes",
        ):
            setattr(self, name, (getattr(self, name) or "").strip())
        self.email = (self.email or "").strip().lower()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class SupplierEvent(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "Supplier created"
        UPDATED = "updated", "Supplier updated"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="supplier_events"
    )
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="history")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="supplier_events",
    )
    action = models.CharField(max_length=8, choices=Action.choices)
    changed_fields = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "supplier", "created_at"], name="sup_evt_org_supp_time_idx")]

    def clean(self):
        if self.supplier_id and self.organization_id and self.supplier.organization_id != self.organization_id:
            raise ValidationError({"supplier": "The supplier must belong to this organization."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Supplier history events cannot be edited.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Supplier history events cannot be deleted.")


class PurchaseOrderSequence(models.Model):
    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, primary_key=True,
        related_name="purchase_order_sequence",
    )
    next_number = models.PositiveBigIntegerField(default=1)

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Purchase orders are available to SMEs."})


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partial", "Partially received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="purchase_orders"
    )
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    order_number = models.CharField(max_length=32)
    currency_code = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter currency code.")],
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    order_date = models.DateField(default=timezone.localdate)
    expected_date = models.DateField(blank=True, null=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="purchase_orders_created",
    )
    ordered_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "order_number"], name="purchase_order_org_number_uniq"),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "ordered", "partial", "received", "cancelled"]),
                name="purchase_order_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "order_date"], name="po_org_status_date_idx")
        ]

    @property
    def total_amount(self):
        return self.items.aggregate(
            total=models.Sum(models.F("quantity") * models.F("unit_cost"), output_field=models.DecimalField(max_digits=18, decimal_places=2))
        )["total"] or Decimal("0.00")

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Purchase orders are available to SMEs."})
        if self.supplier_id and self.organization_id and self.supplier.organization_id != self.organization_id:
            raise ValidationError({"supplier": "The supplier must belong to this organization."})
        if self.expected_date and self.expected_date < self.order_date:
            raise ValidationError({"expected_date": "The expected date cannot be before the order date."})
        if self.pk and not self._state.adding:
            original = type(self).objects.filter(pk=self.pk).first()
            if original and original.organization_id != self.organization_id:
                raise ValidationError({"organization": "A purchase order cannot be moved to another organization."})
            if original:
                allowed = {
                    self.Status.DRAFT: {self.Status.DRAFT, self.Status.ORDERED, self.Status.CANCELLED},
                    self.Status.ORDERED: {self.Status.ORDERED, self.Status.PARTIAL, self.Status.RECEIVED, self.Status.CANCELLED},
                    self.Status.PARTIAL: {self.Status.PARTIAL, self.Status.RECEIVED},
                    self.Status.RECEIVED: {self.Status.RECEIVED},
                    self.Status.CANCELLED: {self.Status.CANCELLED},
                }
                if self.status not in allowed.get(original.status, {original.status}):
                    raise ValidationError({"status": "This purchase order status transition is not allowed."})
                if original.status != self.Status.DRAFT and (
                    original.supplier_id, original.currency_code, original.order_date, original.expected_date, original.notes
                ) != (self.supplier_id, self.currency_code, self.order_date, self.expected_date, self.notes):
                    raise ValidationError("Only draft purchase orders can be edited.")

    def save(self, *args, **kwargs):
        self.order_number = self.order_number.strip()
        self.currency_code = self.currency_code.strip().upper()
        self.notes = self.notes.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.order_number


class PurchaseOrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("business_inventory.Product", on_delete=models.PROTECT, related_name="purchase_order_items")
    description = models.CharField(max_length=200)
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))]
    )
    quantity_received = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))]
    )
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "description"]
        constraints = [
            models.UniqueConstraint(fields=["purchase_order", "position"], name="po_item_order_position_uniq"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="po_item_quantity_positive"),
            models.CheckConstraint(condition=Q(quantity_received__gte=0), name="po_item_received_nonnegative"),
            models.CheckConstraint(condition=Q(unit_cost__gte=0), name="po_item_cost_nonnegative"),
        ]

    @property
    def line_total(self):
        return self.quantity * self.unit_cost

    @property
    def outstanding_quantity(self):
        return self.quantity - self.quantity_received

    def clean(self):
        if self._state.adding and self.purchase_order_id and self.purchase_order.status != PurchaseOrder.Status.DRAFT:
            raise ValidationError("Items can only be added to draft purchase orders.")
        if self.product_id and self.purchase_order_id:
            if self.product.organization_id != self.purchase_order.organization_id:
                raise ValidationError({"product": "The product must belong to the purchase order organization."})
        if self.quantity_received > self.quantity:
            raise ValidationError({"quantity_received": "Received quantity cannot exceed ordered quantity."})
        if self.pk and not self._state.adding:
            original = type(self).objects.filter(pk=self.pk).first()
            if original and original.purchase_order.status != PurchaseOrder.Status.DRAFT:
                if (original.purchase_order_id, original.product_id, original.description, original.quantity, original.unit_cost, original.position) != (
                    self.purchase_order_id, self.product_id, self.description, self.quantity, self.unit_cost, self.position
                ):
                    raise ValidationError("Ordered purchase order items cannot be changed after issue.")
                if self.quantity_received < original.quantity_received:
                    raise ValidationError({"quantity_received": "Received quantity cannot be reduced."})

    def save(self, *args, **kwargs):
        if not self.description and self.product_id:
            self.description = self.product.name
        self.description = self.description.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.purchase_order.status != PurchaseOrder.Status.DRAFT:
            raise ValidationError("Items can only be removed from draft purchase orders.")
        return super().delete(*args, **kwargs)

    def __str__(self):
        return self.description
