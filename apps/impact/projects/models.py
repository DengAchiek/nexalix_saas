"""Tenant-owned projects, project teams, and measurable objectives."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization


class Project(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        ON_HOLD = "on_hold", "On hold"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_projects"
    )
    name = models.CharField(max_length=180)
    code = models.CharField(max_length=32, blank=True)
    summary = models.CharField(max_length=300, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PLANNED)
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="impact_projects_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                condition=~Q(code=""),
                name="impact_project_org_code_uniq",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["planned", "active", "on_hold", "completed", "cancelled"]),
                name="impact_project_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="impact_proj_org_status_idx"),
            models.Index(fields=["organization", "updated_at"], name="impact_proj_org_update_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.NGO:
            raise ValidationError({"organization": "Projects are available to NGO organizations."})
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "The end date must be on or after the start date."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "A project cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.code = self.code.strip().upper()
        self.summary = self.summary.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProjectMember(models.Model):
    class Role(models.TextChoices):
        LEAD = "lead", "Project lead"
        MEMBER = "member", "Team member"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_project_members"
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="members")
    membership = models.ForeignKey(
        "memberships.OrganizationMembership",
        on_delete=models.CASCADE,
        related_name="impact_project_memberships",
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["role", "membership__user__last_name", "membership__user__email"]
        constraints = [
            models.UniqueConstraint(fields=["project", "membership"], name="impact_proj_member_uniq"),
            models.CheckConstraint(
                condition=Q(role__in=["lead", "member"]), name="impact_proj_member_role_valid"
            ),
        ]
        indexes = [models.Index(fields=["organization", "project"], name="impact_pm_org_proj_idx")]

    def clean(self):
        if self.project_id and self.organization_id and self.project.organization_id != self.organization_id:
            raise ValidationError({"project": "The project must belong to this organization."})
        if self.membership_id and self.organization_id:
            if self.membership.organization_id != self.organization_id:
                raise ValidationError({"membership": "Select a member of this organization."})
            if self.membership.status != self.membership.Status.ACTIVE:
                raise ValidationError({"membership": "Only active organization members can join a project."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.membership.user} — {self.project}"


class Objective(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In progress"
        AT_RISK = "at_risk", "At risk"
        ACHIEVED = "achieved", "Achieved"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_objectives"
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="objectives")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PLANNED)
    progress_percent = models.PositiveSmallIntegerField(default=0)
    target_date = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["target_date", "title"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["planned", "in_progress", "at_risk", "achieved"]),
                name="impact_objective_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(progress_percent__gte=0, progress_percent__lte=100),
                name="impact_objective_progress_range",
            ),
        ]
        indexes = [models.Index(fields=["organization", "project", "status"], name="impact_obj_org_proj_status_idx")]

    def clean(self):
        if self.project_id and self.organization_id and self.project.organization_id != self.organization_id:
            raise ValidationError({"project": "The project must belong to this organization."})

    def save(self, *args, **kwargs):
        self.title = self.title.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
