"""Tenant-owned project and programme location records."""
from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.organizations.models import Organization


class ProgramLocation(models.Model):
    class LocationType(models.TextChoices):
        PROJECT_SITE = "project_site", "Project site"
        OFFICE = "office", "Office"
        SERVICE_POINT = "service_point", "Service point"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_locations"
    )
    project = models.ForeignKey(
        "impact_projects.Project", on_delete=models.SET_NULL, blank=True, null=True,
        related_name="locations",
    )
    name = models.CharField(max_length=180)
    location_type = models.CharField(max_length=16, choices=LocationType.choices, default=LocationType.PROJECT_SITE)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6,
        validators=[MinValueValidator(Decimal("-90")), MaxValueValidator(Decimal("90"))],
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6,
        validators=[MinValueValidator(Decimal("-180")), MaxValueValidator(Decimal("180"))],
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="impact_locations_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=models.Q(latitude__gte=-90, latitude__lte=90), name="impact_loc_lat_valid"),
            models.CheckConstraint(condition=models.Q(longitude__gte=-180, longitude__lte=180), name="impact_loc_lon_valid"),
            models.CheckConstraint(condition=models.Q(location_type__in=["project_site", "office", "service_point", "other"]), name="impact_loc_type_valid"),
        ]
        indexes = [
            models.Index(fields=["organization", "location_type", "is_active"], name="impact_loc_org_type_idx"),
            models.Index(fields=["organization", "project"], name="impact_loc_org_project_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.NGO:
            raise ValidationError({"organization": "Programme locations are available to NGO organizations."})
        if self.project_id and self.organization_id and self.project.organization_id != self.organization_id:
            raise ValidationError({"project": "The project must belong to this organization."})
        if self.pk and not self._state.adding:
            original_org = type(self).objects.filter(pk=self.pk).values_list("organization_id", flat=True).first()
            if original_org and original_org != self.organization_id:
                raise ValidationError({"organization": "A location cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.description = self.description.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
