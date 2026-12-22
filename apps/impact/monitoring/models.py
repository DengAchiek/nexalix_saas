"""Tenant-owned indicators, reporting periods, submissions, and approved results."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization
from apps.impact.projects.models import Objective


class Indicator(models.Model):
    class Direction(models.TextChoices):
        INCREASE = "increase", "Higher is better"
        DECREASE = "decrease", "Lower is better"

    class Frequency(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"
        ANNUAL = "annual", "Annual"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_indicators"
    )
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE, related_name="indicators")
    name = models.CharField(max_length=180)
    definition = models.TextField(blank=True)
    unit = models.CharField(max_length=60, default="people")
    direction = models.CharField(max_length=8, choices=Direction.choices, default=Direction.INCREASE)
    frequency = models.CharField(max_length=10, choices=Frequency.choices, default=Frequency.QUARTERLY)
    baseline_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    target_value = models.DecimalField(max_digits=14, decimal_places=2)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(direction__in=["increase", "decrease"]), name="impact_indicator_direction_valid"
            ),
            models.CheckConstraint(
                condition=Q(frequency__in=["monthly", "quarterly", "annual"]), name="impact_indicator_frequency_valid"
            ),
            models.CheckConstraint(
                condition=Q(baseline_value__gte=0) & Q(target_value__gte=0), name="impact_indicator_values_nonnegative"
            ),
        ]
        indexes = [models.Index(fields=["organization", "is_active"], name="impact_ind_org_active_idx")]

    def clean(self):
        if self.objective_id and self.organization_id and self.objective.organization_id != self.organization_id:
            raise ValidationError({"objective": "The objective must belong to this organization."})
        if self.pk and not self._state.adding:
            previous_org = type(self).objects.filter(pk=self.pk).values_list(
                "organization_id", flat=True
            ).first()
            if previous_org and previous_org != self.organization_id:
                raise ValidationError({"organization": "An indicator cannot be moved to another organization."})

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.unit = self.unit.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class IndicatorPeriod(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_indicator_periods"
    )
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name="periods")
    period_start = models.DateField()
    period_end = models.DateField()
    target_value = models.DecimalField(max_digits=14, decimal_places=2, blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["indicator", "period_start"], name="impact_indicator_period_start_uniq"
            ),
            models.CheckConstraint(
                condition=Q(target_value__isnull=True) | Q(target_value__gte=0),
                name="impact_indicator_period_target_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=["organization", "period_start"], name="imp_ip_org_start_idx")]

    def clean(self):
        if self.indicator_id and self.organization_id and self.indicator.organization_id != self.organization_id:
            raise ValidationError({"indicator": "The indicator must belong to this organization."})
        if self.period_end < self.period_start:
            raise ValidationError({"period_end": "The period end must be on or after the start."})
        if self.due_date and self.due_date < self.period_start:
            raise ValidationError({"due_date": "The submission due date must be inside or after the period."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.indicator.name}: {self.period_start} – {self.period_end}"


class DataSubmission(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Needs revision"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_data_submissions"
    )
    period = models.ForeignKey(IndicatorPeriod, on_delete=models.CASCADE, related_name="submissions")
    reported_value = models.DecimalField(max_digits=14, decimal_places=2)
    notes = models.TextField(blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="impact_submissions_made"
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="impact_submissions_reviewed",
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    review_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "approved", "rejected"]),
                name="impact_submission_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(reported_value__gte=0), name="impact_submission_value_nonnegative"
            ),
            models.UniqueConstraint(
                fields=["period"], condition=Q(status="pending"), name="impact_period_pending_submission_uniq"
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "submitted_at"], name="impact_sub_org_status_time_idx")
        ]

    def clean(self):
        if self.period_id and self.organization_id and self.period.organization_id != self.organization_id:
            raise ValidationError({"period": "The reporting period must belong to this organization."})

    def save(self, *args, **kwargs):
        self.notes = self.notes.strip()
        self.review_note = self.review_note.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.period.indicator}: {self.reported_value} ({self.get_status_display()})"


class IndicatorResult(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="impact_indicator_results"
    )
    period = models.OneToOneField(IndicatorPeriod, on_delete=models.CASCADE, related_name="result")
    submission = models.OneToOneField(DataSubmission, on_delete=models.CASCADE, related_name="approved_result")
    value = models.DecimalField(max_digits=14, decimal_places=2)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="impact_results_approved"
    )
    approved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-approved_at"]
        constraints = [models.CheckConstraint(condition=Q(value__gte=0), name="impact_result_value_nonnegative")]

    def clean(self):
        if self.period_id and self.organization_id and self.period.organization_id != self.organization_id:
            raise ValidationError({"period": "The reporting period must belong to this organization."})
        if self.submission_id and self.period_id:
            if self.submission.period_id != self.period_id:
                raise ValidationError({"submission": "The submission must match the reporting period."})
            if self.submission.status != DataSubmission.Status.APPROVED:
                raise ValidationError({"submission": "Only an approved submission can be recorded as a result."})
            if self.submission.reported_value != self.value:
                raise ValidationError({"value": "The result must match the approved submission value."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.period.indicator}: {self.value}"
