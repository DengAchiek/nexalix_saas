"""Organization memberships and secure, expiring invitations."""
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


def invitation_expiry():
    return timezone.now() + timedelta(days=7)


class OrganizationMembership(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        REMOVED = "removed", "Removed"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_memberships",
    )
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="memberships_invited",
        blank=True,
        null=True,
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    joined_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["organization__name", "user__email"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"],
                name="uniq_org_membership_user",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="orgmem_org_status_idx"),
            models.Index(fields=["user", "status"], name="orgmem_user_status_idx"),
        ]

    def clean(self):
        if self.organization_id and self.user_id:
            if (
                not self.user.is_staff
                and self.user.account_type != self.organization.organization_type
            ):
                raise ValidationError({
                    "organization": "This account cannot join a different workspace type."
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def is_owner(self):
        return self.organization.created_by_id == self.user_id

    @property
    def role_name(self):
        if self.is_owner:
            return "Owner"
        assignment = next(iter(self.membership_roles.all()), None)
        return assignment.role.name if assignment else "Member"

    def __str__(self):
        return f"{self.user.email} — {self.organization.name}"


class MembershipRole(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    membership = models.ForeignKey(
        OrganizationMembership,
        on_delete=models.CASCADE,
        related_name="membership_roles",
    )
    role = models.ForeignKey(
        "permissions.Role",
        on_delete=models.CASCADE,
        related_name="membership_roles",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="membership_roles_assigned",
        blank=True,
        null=True,
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["membership__user__email", "role__name"]
        constraints = [
            models.UniqueConstraint(fields=["membership", "role"], name="uniq_membership_role"),
        ]
        indexes = [
            models.Index(fields=["membership", "role"], name="memrole_membership_role_idx"),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.membership_id and self.role_id:
            if self.membership.organization_id != self.role.organization_id:
                raise ValidationError({"role": "The role must belong to the membership organization."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.membership}: {self.role.name}"


class OrganizationInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    email = models.EmailField()
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="organization_invitations_sent",
        blank=True,
        null=True,
    )
    role = models.ForeignKey(
        "permissions.Role",
        on_delete=models.SET_NULL,
        related_name="invitations",
        blank=True,
        null=True,
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(default=invitation_expiry, db_index=True)
    accepted_at = models.DateTimeField(blank=True, null=True)
    revoked_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "email"],
                condition=Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="org_invite_pending_email_uniq",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "email", "expires_at"], name="invite_org_email_exp_idx")
        ]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    @property
    def is_pending(self):
        return (
            self.accepted_at is None
            and self.revoked_at is None
            and self.expires_at > timezone.now()
        )

    def __str__(self):
        return f"{self.email} — {self.organization.name}"
