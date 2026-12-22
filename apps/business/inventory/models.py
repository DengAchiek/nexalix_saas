"""Products and an append-only, tenant-scoped stock movement ledger."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, DecimalField, F, Q, Sum, When

from apps.organizations.models import Organization
from apps.business.suppliers.models import Supplier


class ProductCategory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="business_product_categories"
    )
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="product_category_org_name_uniq")
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Product categories are available to SME organizations."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.description = self.description.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="business_products"
    )
    category = models.ForeignKey(
        ProductCategory, on_delete=models.SET_NULL, blank=True, null=True, related_name="products"
    )
    preferred_supplier = models.ForeignKey(
        Supplier, on_delete=models.SET_NULL, blank=True, null=True, related_name="products"
    )
    sku = models.CharField(max_length=50, blank=True)
    name = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    unit = models.CharField(max_length=24, default="unit")
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "sku"], condition=~Q(sku=""), name="product_org_sku_uniq"
            ),
            models.CheckConstraint(condition=Q(reorder_level__gte=0), name="product_reorder_nonnegative"),
        ]
        indexes = [
            models.Index(fields=["organization", "is_active"], name="product_org_active_idx"),
            models.Index(fields=["organization", "name"], name="product_org_name_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Products are available to SME organizations."})
        if self.category_id and self.organization_id and self.category.organization_id != self.organization_id:
            raise ValidationError({"category": "The category must belong to this organization."})
        if self.preferred_supplier_id and self.organization_id:
            if self.preferred_supplier.organization_id != self.organization_id:
                raise ValidationError({"preferred_supplier": "The supplier must belong to this organization."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "A product cannot be moved to another organization."})

    @property
    def stock_on_hand(self):
        from .services import stock_on_hand

        return stock_on_hand(self)

    @property
    def is_low_stock(self):
        return self.stock_on_hand <= self.reorder_level

    def save(self, *args, **kwargs):
        self.sku = self.sku.strip().upper()
        self.name = self.name.strip()
        self.description = self.description.strip()
        self.unit = self.unit.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.sku} — {self.name}" if self.sku else self.name


class StockMovement(models.Model):
    class Kind(models.TextChoices):
        RECEIVED = "received", "Stock received"
        SALE = "sale", "Sale"
        CUSTOMER_RETURN = "return", "Customer return"
        MANUAL_IN = "manual_in", "Manual stock in"
        MANUAL_OUT = "manual_out", "Manual stock out"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="business_stock_movements"
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    reference = models.CharField(max_length=100, blank=True)
    notes = models.CharField(max_length=400, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="business_stock_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=["received", "sale", "return", "manual_in", "manual_out"]),
                name="stock_movement_kind_valid",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="stock_movement_quantity_positive"),
        ]
        indexes = [
            models.Index(fields=["organization", "product", "created_at"], name="stk_mv_org_prod_time_idx")
        ]

    @property
    def delta(self):
        if self.kind in {self.Kind.RECEIVED, self.Kind.CUSTOMER_RETURN, self.Kind.MANUAL_IN}:
            return self.quantity
        return -self.quantity

    def clean(self):
        if self.product_id and self.organization_id and self.product.organization_id != self.organization_id:
            raise ValidationError({"product": "The product must belong to this organization."})
        if self.kind in {self.Kind.SALE, self.Kind.MANUAL_OUT} and self.product_id:
            prior_movements = type(self).objects.filter(product_id=self.product_id)
            if self.pk:
                prior_movements = prior_movements.exclude(pk=self.pk)
            current = prior_movements.aggregate(
                total=Sum(Case(
                    When(kind__in=[self.Kind.RECEIVED, self.Kind.CUSTOMER_RETURN, self.Kind.MANUAL_IN], then=F("quantity")),
                    default=-F("quantity"),
                    output_field=DecimalField(max_digits=16, decimal_places=3),
                ))
            )["total"] or 0
            if self.quantity and self.quantity > current:
                raise ValidationError({"quantity": "The stock-out quantity exceeds current stock."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Stock movements cannot be edited. Add a correcting movement instead.")
        self.reference = self.reference.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements cannot be deleted. Add a correcting movement instead.")

    def __str__(self):
        return f"{self.product}: {self.kind} {self.quantity}"
