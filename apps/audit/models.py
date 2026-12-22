"""Append-only organization audit events."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from apps.organizations.models import Organization


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="audit_events"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="audit_events",
    )
    action = models.CharField(
        max_length=48,
        validators=[RegexValidator(r"^[a-z][a-z0-9_.-]*$", "Use a lowercase audit action code.")],
    )
    resource_type = models.CharField(
        max_length=48,
        validators=[RegexValidator(r"^[a-z][a-z0-9_.-]*$", "Use a lowercase resource type.")],
    )
    resource_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=240)
    metadata = models.JSONField(default=dict, blank=True)
    remote_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "created_at"], name="audit_org_created_idx"),
            models.Index(fields=["organization", "resource_type", "created_at"], name="audit_org_resource_idx"),
            models.Index(fields=["organization", "action", "created_at"], name="audit_org_action_idx"),
        ]

    def clean(self):
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Audit metadata must be an object."})
        if self.pk and not self._state.adding:
            original_org = type(self).objects.filter(pk=self.pk).values_list("organization_id", flat=True).first()
            if original_org and original_org != self.organization_id:
                raise ValidationError({"organization": "Audit events cannot be moved between organizations."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Audit events cannot be edited after creation.")
        self.action = self.action.strip().lower()
        self.resource_type = self.resource_type.strip().lower()
        self.resource_id = self.resource_id.strip()[:64]
        self.summary = self.summary.strip()[:240]
        self.user_agent = self.user_agent.strip()[:255]
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit events cannot be deleted.")

    def __str__(self):
        return f"{self.action}: {self.summary}"
