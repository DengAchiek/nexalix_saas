"""Donor relationships, grant lifecycle, and project budget allocations."""
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization
from apps.impact.projects.models import Project


class Donor(models.Model):
    class Type(models.TextChoices):
        GOVERNMENT = "government", "Government"
        FOUNDATION = "foundation", "Foundation"
        MULTILATERAL = "multilateral", "Multilateral organization"
        CORPORATE = "corporate", "Corporate"
        INDIVIDUAL = "individual", "Individual"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_donors"
    )
    name = models.CharField(max_length=180)
    donor_type = models.CharField(max_length=14, choices=Type.choices, default=Type.FOUNDATION)
    contact_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    notes = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="impact_donor_org_name_uniq"),
            models.CheckConstraint(
                condition=Q(donor_type__in=["government", "foundation", "multilateral", "corporate", "individual", "other"]),
                name="impact_donor_type_valid",
            ),
        ]
        indexes = [models.Index(fields=["organization", "is_active"], name="impact_donor_org_active_idx")]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.NGO:
            raise ValidationError({"organization": "Donors are available to NGO organizations."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.contact_name = self.contact_name.strip()
        self.email = self.email.strip().lower()
        self.website = self.website.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Grant(models.Model):
    class Status(models.TextChoices):
        PIPELINE = "pipeline", "Pipeline"
        SUBMITTED = "submitted", "Submitted"
        AWARDED = "awarded", "Awarded"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"
        DECLINED = "declined", "Declined"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_grants"
    )
    donor = models.ForeignKey(Donor, on_delete=models.PROTECT, related_name="grants")
    title = models.CharField(max_length=180)
    reference_code = models.CharField(max_length=40, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PIPELINE)
    requested_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    awarded_amount = models.DecimalField(max_digits=16, decimal_places=2, blank=True, null=True)
    currency = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Enter a three-letter currency code.")],
    )
    application_due_date = models.DateField(blank=True, null=True)
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "title"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "reference_code"], condition=~Q(reference_code=""),
                name="impact_grant_reference_uniq",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pipeline", "submitted", "awarded", "active", "closed", "declined"]),
                name="impact_grant_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(requested_amount__gte=0) & (Q(awarded_amount__isnull=True) | Q(awarded_amount__gte=0)),
                name="impact_grant_amounts_nonnegative",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="impact_grant_org_status_idx"),
            models.Index(fields=["organization", "end_date"], name="impact_grant_org_end_date_idx"),
        ]

    def clean(self):
        if self.donor_id and self.organization_id and self.donor.organization_id != self.organization_id:
            raise ValidationError({"donor": "The donor must belong to this organization."})
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "The grant end date must be on or after its start date."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "A grant cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.title = self.title.strip()
        self.reference_code = self.reference_code.strip().upper()
        self.currency = self.currency.strip().upper()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class ProjectBudget(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_project_budgets"
    )
    grant = models.ForeignKey(Grant, on_delete=models.CASCADE, related_name="budgets")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="grant_budgets")
    category = models.CharField(max_length=120)
    allocated_amount = models.DecimalField(max_digits=16, decimal_places=2)
    spent_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    notes = models.CharField(max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["project__name", "category"]
        constraints = [
            models.UniqueConstraint(
                fields=["grant", "project", "category"], name="impact_budget_grant_project_category_uniq"
            ),
            models.CheckConstraint(
                condition=Q(allocated_amount__gte=0) & Q(spent_amount__gte=0),
                name="impact_budget_amounts_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=["organization", "project"], name="impact_budget_org_project_idx")]

    def clean(self):
        if self.grant_id and self.project_id and self.grant.organization_id != self.project.organization_id:
            raise ValidationError("The grant and project must belong to the same organization.")
        if self.organization_id:
            if self.grant_id and self.grant.organization_id != self.organization_id:
                raise ValidationError({"grant": "The grant must belong to this organization."})
            if self.project_id and self.project.organization_id != self.organization_id:
                raise ValidationError({"project": "The project must belong to this organization."})

    @property
    def remaining_amount(self):
        return self.allocated_amount - self.spent_amount

    def save(self, *args, **kwargs):
        self.category = self.category.strip()
        self.notes = self.notes.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.grant} · {self.project} · {self.category}"
