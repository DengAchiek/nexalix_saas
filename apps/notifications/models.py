"""User-owned in-app notifications with optional organization scope."""
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.organizations.models import Organization


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, blank=True, null=True,
        related_name="notifications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True,
        related_name="notifications_sent",
    )
    kind = models.CharField(max_length=48)
    title = models.CharField(max_length=160)
    body = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=255, blank=True)
    read_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "read_at", "created_at"], name="notif_user_read_created_idx"),
            models.Index(fields=["organization", "created_at"], name="notif_org_created_idx"),
        ]

    def clean(self):
        if self.organization_id and not self.organization.memberships.filter(
            user_id=self.recipient_id, status="active"
        ).exists():
            raise ValidationError({"recipient": "Organization notifications require an active organization member."})
        if self.link and (not self.link.startswith("/") or self.link.startswith("//")):
            raise ValidationError({"link": "Notification links must point to a local application path."})

    def save(self, *args, **kwargs):
        self.kind = self.kind.strip().lower()
        self.title = self.title.strip()
        self.body = self.body.strip()
        self.link = self.link.strip()
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def is_unread(self):
        return self.read_at is None

    def mark_read(self, at=None):
        if self.read_at is None:
            self.read_at = at or timezone.now()
            self.save(update_fields=["read_at"])

    def __str__(self):
        return self.title
