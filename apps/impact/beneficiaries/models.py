"""Minimal beneficiary registry, project enrollment, and consent history."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization
from apps.impact.projects.models import Project


class Beneficiary(models.Model):
    class Type(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        HOUSEHOLD = "household", "Household"
        ORGANIZATION = "organization", "Community organization"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        ARCHIVED = "archived", "Archived"

    class AgeGroup(models.TextChoices):
        UNDER_5 = "under_5", "Under 5"
        AGE_5_17 = "5_17", "5–17"
        AGE_18_24 = "18_24", "18–24"
        AGE_25_59 = "25_59", "25–59"
        AGE_60_PLUS = "60_plus", "60+"
        NOT_RECORDED = "not_recorded", "Not recorded"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_beneficiaries"
    )
    reference_code = models.CharField(max_length=40, blank=True)
    display_name = models.CharField(max_length=180)
    beneficiary_type = models.CharField(max_length=14, choices=Type.choices, default=Type.INDIVIDUAL)
    age_group = models.CharField(max_length=12, choices=AgeGroup.choices, default=AgeGroup.NOT_RECORDED)
    gender = models.CharField(max_length=40, blank=True)
    locality = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "reference_code"],
                condition=~Q(reference_code=""),
                name="impact_beneficiary_reference_uniq",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive", "archived"]),
                name="impact_beneficiary_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="impact_ben_org_status_idx"),
            models.Index(fields=["organization", "display_name"], name="impact_ben_org_name_idx"),
        ]

    def clean(self):
        if self.organization_id and self.organization.organization_type != Organization.Type.NGO:
            raise ValidationError({"organization": "Beneficiaries are available to NGO organizations."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "A beneficiary cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.display_name = self.display_name.strip()
        self.reference_code = self.reference_code.strip().upper()
        self.gender = self.gender.strip()
        self.locality = self.locality.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def has_current_consent_for(self, scope):
        latest = self.consents.filter(scope=scope).order_by("-effective_at", "-created_at").first()
        return bool(latest and latest.action == ConsentRecord.Action.GRANTED)

    def __str__(self):
        return self.display_name


class ProjectEnrollment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_enrollments"
    )
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.CASCADE, related_name="enrollments")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="beneficiary_enrollments")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    enrolled_at = models.DateField()
    notes = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-enrolled_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["beneficiary", "project"], name="impact_beneficiary_project_enrollment_uniq"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "completed", "withdrawn"]),
                name="impact_enrollment_status_valid",
            ),
        ]
        indexes = [models.Index(fields=["organization", "project", "status"], name="imp_enr_org_proj_status_idx")]

    def clean(self):
        if self.beneficiary_id and self.project_id and self.beneficiary.organization_id != self.project.organization_id:
            raise ValidationError("The beneficiary and project must belong to the same organization.")
        if self.organization_id:
            if self.beneficiary_id and self.beneficiary.organization_id != self.organization_id:
                raise ValidationError({"beneficiary": "The beneficiary must belong to this organization."})
            if self.project_id and self.project.organization_id != self.organization_id:
                raise ValidationError({"project": "The project must belong to this organization."})

    def save(self, *args, **kwargs):
        self.notes = self.notes.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.beneficiary} — {self.project}"


class ConsentRecord(models.Model):
    class Action(models.TextChoices):
        GRANTED = "granted", "Consent granted"
        WITHDRAWN = "withdrawn", "Consent withdrawn"

    class Scope(models.TextChoices):
        PROGRAM = "program", "Program participation"
        DATA = "data", "Personal data use"
        PHOTO = "photo", "Photo or media use"

    class Method(models.TextChoices):
        WRITTEN = "written", "Written"
        VERBAL = "verbal", "Verbal"
        DIGITAL = "digital", "Digital"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_consent_records"
    )
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.CASCADE, related_name="consents")
    scope = models.CharField(max_length=10, choices=Scope.choices)
    action = models.CharField(max_length=10, choices=Action.choices)
    method = models.CharField(max_length=10, choices=Method.choices)
    effective_at = models.DateField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="impact_consents_recorded"
    )
    previous_record = models.ForeignKey(
        "self", on_delete=models.PROTECT, blank=True, null=True, related_name="superseded_by"
    )
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_at", "-created_at"]
        indexes = [models.Index(fields=["organization", "beneficiary", "scope"], name="imp_con_org_ben_scope_idx")]

    def clean(self):
        if self.beneficiary_id and self.organization_id and self.beneficiary.organization_id != self.organization_id:
            raise ValidationError({"beneficiary": "The beneficiary must belong to this organization."})
        if self.previous_record_id:
            if self.previous_record.organization_id != self.organization_id:
                raise ValidationError({"previous_record": "The previous consent must belong to this organization."})
            if self.previous_record.beneficiary_id != self.beneficiary_id:
                raise ValidationError({"previous_record": "The previous consent must belong to the same beneficiary."})
            if self.previous_record.scope != self.scope:
                raise ValidationError({"previous_record": "Consent history must use the same scope."})

    def save(self, *args, **kwargs):
        self.note = self.note.strip()
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Consent history records cannot be edited. Add a new event instead.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Consent history records cannot be deleted.")

    def __str__(self):
        return f"{self.beneficiary}: {self.get_scope_display()} — {self.get_action_display()}"
