"""Customer records and an append-only record of customer changes."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization


class Customer(models.Model):
    class CustomerType(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        BUSINESS = "business", "Business"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="business_customers",
    )
    name = models.CharField(max_length=200)
    customer_type = models.CharField(
        max_length=12,
        choices=CustomerType.choices,
        default=CustomerType.BUSINESS,
    )
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    category = models.CharField(max_length=100, blank=True)
    tax_identifier = models.CharField(max_length=80, blank=True)
    website = models.URLField(blank=True)
    billing_address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "created_at"]
        indexes = [
            models.Index(fields=["organization", "status"], name="cust_org_status_idx"),
            models.Index(fields=["organization", "name"], name="cust_org_name_idx"),
            models.Index(fields=["organization", "created_at"], name="cust_org_created_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive"]),
                name="customer_status_valid",
            ),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Customers are only available to SME organizations."})
        if self.pk and not self._state.adding:
            original_organization_id = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if original_organization_id and original_organization_id != self.organization_id:
                raise ValidationError({"organization": "A customer cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.email = self.email.strip().lower()
        self.phone_number = self.phone_number.strip()
        self.category = self.category.strip()
        self.tax_identifier = self.tax_identifier.strip()
        self.website = self.website.strip()
        self.billing_address = self.billing_address.strip()
        self.city = self.city.strip()
        self.country = self.country.strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class CustomerEvent(models.Model):
    """Append-only customer history; stores changed field names, not old values."""

    class Action(models.TextChoices):
        CREATED = "created", "Customer created"
        UPDATED = "updated", "Customer updated"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="customer_events",
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.CASCADE,
        related_name="history",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="customer_events",
        blank=True,
        null=True,
    )
    action = models.CharField(max_length=8, choices=Action.choices)
    changed_fields = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "customer", "created_at"], name="cust_evt_org_customer_idx"),
        ]

    def clean(self):
        if self.organization_id and self.customer_id:
            if self.organization_id != self.customer.organization_id:
                raise ValidationError({"customer": "The customer must belong to this organization."})
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Customer history is only available to SME organizations."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Customer history events cannot be changed after creation.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Customer history events cannot be deleted.")

    def __str__(self):
        return f"{self.customer.name}: {self.get_action_display()}"
