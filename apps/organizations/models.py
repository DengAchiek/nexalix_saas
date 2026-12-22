"""Organizations shared by Nexalix Business and Nexalix Impact."""
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q


def organization_logo_upload_to(instance, filename):
    """Avoid storing user-supplied logo filenames or paths."""
    extension = Path(filename).suffix.lower()
    return f"organizations/logos/{uuid4().hex}{extension}"


class Organization(models.Model):
    class Type(models.TextChoices):
        SME = "sme", "Small or medium business"
        NGO = "ngo", "Non-governmental organization"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        CLOSED = "closed", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    name = models.CharField(max_length=200)
    organization_type = models.CharField(max_length=8, choices=Type.choices)
    logo = models.ImageField(upload_to=organization_logo_upload_to, blank=True)
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    physical_address = models.CharField(max_length=255, blank=True)
    country = models.CharField(max_length=100, blank=True)
    website = models.URLField(blank=True)
    registration_details = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="organizations_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "created_at"]
        indexes = [models.Index(fields=["created_by", "status"], name="org_creator_status_idx")]

    def __str__(self):
        return self.name


class BusinessProfile(models.Model):
    """SME-specific settings that extend, rather than duplicate, Organization."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name="business_profile",
    )
    trading_name = models.CharField(max_length=200, blank=True)
    industry = models.CharField(max_length=120, blank=True)
    tax_identifier = models.CharField(max_length=80, blank=True)
    currency_code = models.CharField(
        max_length=3,
        blank=True,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter uppercase currency code.")],
    )
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["organization__name"]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            raise ValidationError({"organization": "Business profiles are only available to SMEs."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.trading_name or self.organization.name


class Branch(models.Model):
    """A physical or operational location belonging to an SME organization."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="business_branches",
    )
    business_profile = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="branches",
    )
    name = models.CharField(max_length=160)
    code = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, blank=True)
    is_headquarters = models.BooleanField(default=False)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                condition=~Q(code=""),
                name="uniq_business_branch_code",
            ),
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(is_headquarters=True),
                name="uniq_business_headquarters",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="branch_org_status_idx"),
        ]

    def clean(self):
        errors = {}
        if self.organization_id and self.organization.organization_type != Organization.Type.SME:
            errors["organization"] = "Branches are only available to SMEs."
        if (
            self.organization_id
            and self.business_profile_id
            and self.business_profile.organization_id != self.organization_id
        ):
            errors["business_profile"] = "The business profile must belong to this organization."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name
