"""Immutable, tenant-scoped snapshots of programme performance."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organizations.models import Organization
from apps.impact.projects.models import Project


class Report(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_reports"
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="reports")
    title = models.CharField(max_length=180)
    period_start = models.DateField()
    period_end = models.DateField()
    snapshot = models.JSONField(default=dict)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="impact_reports_created",
    )
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-generated_at"]
        indexes = [models.Index(fields=["organization", "generated_at"], name="imp_rep_org_gen_idx")]

    def clean(self):
        if self.project_id and self.organization_id and self.project.organization_id != self.organization_id:
            raise ValidationError({"project": "The project must belong to this organization."})
        if self.period_end < self.period_start:
            raise ValidationError({"period_end": "The report end date must be on or after its start date."})
        if self.pk and not self._state.adding:
            raise ValidationError("Generated report snapshots cannot be edited. Generate a new report instead.")

    def save(self, *args, **kwargs):
        self.title = self.title.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Generated report snapshots cannot be deleted.")

    def __str__(self):
        return self.title
