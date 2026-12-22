"""
Custom user model.

Defined in Phase 1 because Django cannot switch AUTH_USER_MODEL safely once
other tables reference it. Profile photo, email verification and security
settings are added in Phase 2.
"""
from pathlib import Path
from uuid import uuid4

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models

from .managers import UserManager


def profile_avatar_upload_to(instance, filename):
    """Store avatars under opaque names instead of user-supplied filenames."""
    extension = Path(filename).suffix.lower()
    return f"profiles/{uuid4().hex}{extension}"


class User(AbstractUser):
    class AccountType(models.TextChoices):
        PERSONAL = "personal", "Personal"
        SME = "sme", "SME business"
        NGO = "ngo", "NGO / Organization"

    username = None
    email = models.EmailField("email address", unique=True)
    account_type = models.CharField(
        max_length=8,
        choices=AccountType.choices,
        default=AccountType.PERSONAL,
    )
    email_verified_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        if self.pk and not self._state.adding:
            previous_type = type(self).objects.filter(pk=self.pk).values_list(
                "account_type", flat=True
            ).first()
            if previous_type and previous_type != self.account_type:
                raise ValidationError({
                    "account_type": "The account workspace type is fixed at sign-up."
                })
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.email


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    phone_number = models.CharField(max_length=32, blank=True)
    bio = models.CharField(max_length=500, blank=True)
    avatar = models.ImageField(upload_to=profile_avatar_upload_to, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__email"]

    def __str__(self):
        return f"Profile for {self.user.email}"


class PersonalWorkspace(models.Model):
    """Private personal workspace owned by one individual account."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="personal_workspace",
    )
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
