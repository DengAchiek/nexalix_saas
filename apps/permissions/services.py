"""Permission catalog, default role setup, and permission checks."""
from django.db import transaction

from apps.memberships.models import OrganizationMembership

from .catalog import DEFAULT_ROLE_DESCRIPTIONS, permission_definitions, role_permission_codes
from .models import Permission, Role, RolePermission

ROLE_NAMES = {
    "owner": "Owner",
    "administrator": "Administrator",
    "manager": "Manager",
    "staff": "Staff",
    "viewer": "Viewer",
}


@transaction.atomic
def ensure_default_roles(organization):
    permissions_by_code = {}
    for definition in permission_definitions():
        permission, _ = Permission.objects.update_or_create(
            code=definition["code"],
            defaults={
                "product": definition["product"],
                "module": definition["module"],
                "action": definition["action"],
                "description": definition["description"],
            },
        )
        permissions_by_code[permission.code] = permission

    role_codes = role_permission_codes()
    roles = {}
    for key, name in ROLE_NAMES.items():
        role, _ = Role.objects.get_or_create(
            organization=organization,
            key=key,
            defaults={
                "name": name,
                "description": DEFAULT_ROLE_DESCRIPTIONS[key],
                "is_system": True,
            },
        )
        role.name = name
        role.description = DEFAULT_ROLE_DESCRIPTIONS[key]
        role.is_system = True
        role.save(update_fields=["name", "description", "is_system", "updated_at"])
        RolePermission.objects.filter(role=role).exclude(
            permission__code__in=role_codes[key]
        ).delete()
        existing_codes = set(
            RolePermission.objects.filter(role=role).values_list("permission__code", flat=True)
        )
        RolePermission.objects.bulk_create(
            [
                RolePermission(role=role, permission=permissions_by_code[code])
                for code in role_codes[key] - existing_codes
            ]
        )
        roles[key] = role
    return roles


@transaction.atomic
def assign_membership_role(membership, role, assigned_by=None):
    if membership.organization_id != role.organization_id:
        raise ValueError("A membership can only receive a role from its organization.")
    if membership.status != OrganizationMembership.Status.ACTIVE:
        raise ValueError("A role can only be assigned to an active membership.")
    membership.membership_roles.exclude(role=role).delete()
    assignment, created = membership.membership_roles.get_or_create(
        role=role,
        defaults={"assigned_by": assigned_by},
    )
    if not created and assigned_by and assignment.assigned_by_id != assigned_by.pk:
        assignment.assigned_by = assigned_by
        assignment.save(update_fields=["assigned_by"])
    return assignment


def active_membership_for(user, organization):
    if not user or not user.is_authenticated:
        return None
    if (
        not user.is_staff
        and getattr(user, "account_type", None) != organization.organization_type
    ):
        return None
    return OrganizationMembership.objects.select_related("organization", "user").filter(
        organization=organization,
        user=user,
        status=OrganizationMembership.Status.ACTIVE,
        organization__status="active",
    ).first()


def membership_has_permission(membership, permission_code):
    if (
        membership is None
        or membership.status != OrganizationMembership.Status.ACTIVE
        or membership.organization.status != "active"
    ):
        return False
    if membership.is_owner:
        return True
    return membership.membership_roles.filter(
        role__organization_id=membership.organization_id,
        role__permissions__code=permission_code,
    ).exists()


def user_has_organization_permission(user, organization, permission_code):
    return membership_has_permission(active_membership_for(user, organization), permission_code)
