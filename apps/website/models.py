"""Public enquiries submitted through Nexalix contact forms."""
from django.db import models


class ContactInquiry(models.Model):
    class WorkspaceType(models.TextChoices):
        PERSONAL = "personal", "Personal"
        SME = "sme", "SME business"
        NGO = "ngo", "NGO / Organization"

    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_PROGRESS = "in_progress", "In progress"
        CLOSED = "closed", "Closed"

    name = models.CharField(max_length=150)
    email = models.EmailField()
    workspace_type = models.CharField(
        max_length=8,
        choices=WorkspaceType.choices,
        blank=True,
    )
    organization_name = models.CharField(max_length=200, blank=True)
    message = models.TextField(max_length=4000)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} — {self.created_at:%Y-%m-%d}"
