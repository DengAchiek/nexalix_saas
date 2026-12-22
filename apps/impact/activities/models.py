"""Project activities with assignment, priority, and delivery tracking."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.memberships.models import OrganizationMembership
from apps.organizations.models import Organization
from apps.impact.projects.models import Project


class Activity(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In progress"
        BLOCKED = "blocked", "Blocked"
        COMPLETED = "completed", "Completed"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_activities"
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="activities")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PLANNED)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    progress_percent = models.PositiveSmallIntegerField(default=0)
    assigned_to = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="impact_activities_assigned",
    )
    start_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="impact_activities_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "title"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["planned", "in_progress", "blocked", "completed"]),
                name="impact_activity_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(priority__in=["low", "normal", "high", "urgent"]),
                name="impact_activity_priority_valid",
            ),
            models.CheckConstraint(
                condition=Q(progress_percent__gte=0, progress_percent__lte=100),
                name="impact_activity_progress_range",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "due_date"], name="impact_act_org_status_due_idx"),
            models.Index(fields=["project", "status"], name="impact_act_project_status_idx"),
        ]

    def clean(self):
        if self.project_id and self.organization_id:
            if self.project.organization_id != self.organization_id:
                raise ValidationError({"project": "The project must belong to this organization."})
        if self.assigned_to_id and self.organization_id:
            if self.assigned_to.organization_id != self.organization_id:
                raise ValidationError({"assigned_to": "The assignee must belong to this organization."})
            if self.assigned_to.status != OrganizationMembership.Status.ACTIVE:
                raise ValidationError({"assigned_to": "Activities can only be assigned to active members."})
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValidationError({"due_date": "The due date must be on or after the start date."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "An activity cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.title = self.title.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
