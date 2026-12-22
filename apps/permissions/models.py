"""Organization-scoped roles and product/module capabilities."""
from uuid import uuid4

from django.db import models


class Permission(models.Model):
    class Product(models.TextChoices):
        PLATFORM = "platform", "Shared platform"
        BUSINESS = "business", "Nexalix Business"
        IMPACT = "impact", "Nexalix Impact"

    class Action(models.TextChoices):
        VIEW = "view", "View"
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        DELETE = "delete", "Delete"
        MANAGE = "manage", "Manage"
        INVITE = "invite", "Invite"
        ASSIGN = "assign", "Assign"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    code = models.CharField(max_length=100, unique=True)
    product = models.CharField(max_length=12, choices=Product.choices)
    module = models.SlugField(max_length=64)
    action = models.CharField(max_length=12, choices=Action.choices)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["product", "module", "action"]
        indexes = [models.Index(fields=["product", "module"], name="perm_product_module_idx")]

    def __str__(self):
        return self.code


class Role(models.Model):
    class Key(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMINISTRATOR = "administrator", "Administrator"
        MANAGER = "manager", "Manager"
        STAFF = "staff", "Staff"
        VIEWER = "viewer", "Viewer"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        related_name="roles",
    )
    key = models.SlugField(max_length=32)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=255, blank=True)
    is_system = models.BooleanField(default=True)
    permissions = models.ManyToManyField(
        Permission,
        through="RolePermission",
        related_name="roles",
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "key"], name="uniq_org_role_key")
        ]
        indexes = [models.Index(fields=["organization", "is_system"], name="role_org_system_idx")]

    def __str__(self):
        return f"{self.name} — {self.organization.name}"


class RolePermission(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="role_permissions")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_permission")
        ]
        indexes = [models.Index(fields=["permission", "role"], name="roleperm_perm_role_idx")]

    def __str__(self):
        return f"{self.role.key}: {self.permission.code}"
