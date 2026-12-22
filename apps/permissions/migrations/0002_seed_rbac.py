from django.db import migrations


MODULE_ACTIONS = {
    "platform": {
        "organization": ("view", "update"),
        "members": ("view", "invite", "manage"),
        "roles": ("view", "assign", "manage"),
        "subscription": ("view", "manage"),
        "audit": ("view",),
    },
    "business": {
        "dashboard": ("view",),
        "finance": ("view", "create", "update", "delete"),
        "invoicing": ("view", "create", "update", "delete"),
        "customers": ("view", "create", "update", "delete"),
        "suppliers": ("view", "create", "update", "delete"),
        "inventory": ("view", "create", "update", "delete"),
        "analytics": ("view",),
    },
    "impact": {
        "dashboard": ("view",),
        "projects": ("view", "create", "update", "delete"),
        "activities": ("view", "create", "update", "delete"),
        "monitoring": ("view", "create", "update", "delete"),
        "beneficiaries": ("view", "create", "update", "delete"),
        "reporting": ("view",),
        "grants": ("view", "create", "update", "delete"),
        "gis": ("view",),
    },
}

ROLE_NAMES = {
    "owner": "Owner",
    "administrator": "Administrator",
    "manager": "Manager",
    "staff": "Staff",
    "viewer": "Viewer",
}

ROLE_DESCRIPTIONS = {
    "owner": "Full access to the organization and all enabled products.",
    "administrator": "Manages organization settings, team access, and operations.",
    "manager": "Creates and updates operational records across assigned product modules.",
    "staff": "Works with day-to-day records and views operational dashboards.",
    "viewer": "Read-only access to available organization modules.",
}


def permission_codes():
    result = {}
    for product, modules in MODULE_ACTIONS.items():
        for module, actions in modules.items():
            for action in actions:
                code = f"{product}.{module}.{action}"
                result[code] = (product, module, action)
    return result


def role_codes(catalog):
    all_codes = set(catalog)
    view_codes = {
        code
        for code, (_, _, action) in catalog.items()
        if action == "view" and code != "impact.beneficiaries.view"
    }
    manager_codes = {
        code
        for code, (product, module, action) in catalog.items()
        if product in {"business", "impact"}
        and action in {"view", "create", "update"}
        and module != "beneficiaries"
    }
    staff_codes = view_codes | {
        "business.invoicing.create",
        "business.invoicing.update",
        "business.customers.create",
        "business.customers.update",
        "impact.projects.create",
        "impact.projects.update",
        "impact.activities.create",
        "impact.activities.update",
        "impact.monitoring.create",
        "impact.monitoring.update",
    }
    return {
        "owner": all_codes,
        "administrator": all_codes,
        "manager": manager_codes,
        "staff": staff_codes,
        "viewer": view_codes,
    }


def seed_roles_and_assignments(apps, schema_editor):
    Organization = apps.get_model("organizations", "Organization")
    OrganizationMembership = apps.get_model("memberships", "OrganizationMembership")
    MembershipRole = apps.get_model("memberships", "MembershipRole")
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    OrganizationInvitation = apps.get_model("memberships", "OrganizationInvitation")
    database = schema_editor.connection.alias

    catalog = permission_codes()
    permission_objects = {}
    for code, (product, module, action) in catalog.items():
        permission, _ = Permission.objects.using(database).get_or_create(
            code=code,
            defaults={
                "product": product,
                "module": module,
                "action": action,
                "description": f"{action.title()} {module.replace('_', ' ')} access in {product}.",
            },
        )
        permission_objects[code] = permission

    role_permissions = role_codes(catalog)
    for organization in Organization.objects.using(database).iterator():
        roles = {}
        for key, name in ROLE_NAMES.items():
            role, _ = Role.objects.using(database).get_or_create(
                organization_id=organization.pk,
                key=key,
                defaults={
                    "name": name,
                    "description": ROLE_DESCRIPTIONS[key],
                    "is_system": True,
                },
            )
            roles[key] = role
            for code in role_permissions[key]:
                RolePermission.objects.using(database).get_or_create(
                    role_id=role.pk,
                    permission_id=permission_objects[code].pk,
                )

        membership, _ = OrganizationMembership.objects.using(database).get_or_create(
            organization_id=organization.pk,
            user_id=organization.created_by_id,
            defaults={"status": "active"},
        )
        owner_role = roles["owner"]
        MembershipRole.objects.using(database).get_or_create(
            membership_id=membership.pk,
            role_id=owner_role.pk,
            defaults={"assigned_by_id": organization.created_by_id},
        )

        for other_membership in OrganizationMembership.objects.using(database).filter(
            organization_id=organization.pk
        ).exclude(pk=membership.pk):
            MembershipRole.objects.using(database).get_or_create(
                membership_id=other_membership.pk,
                role_id=roles["staff"].pk,
                defaults={"assigned_by_id": organization.created_by_id},
            )
        OrganizationInvitation.objects.using(database).filter(
            organization_id=organization.pk,
            role__isnull=True,
        ).update(role_id=roles["staff"].pk)


class Migration(migrations.Migration):
    dependencies = [
        ("memberships", "0004_organizationinvitation_role_and_more"),
        ("permissions", "0001_initial"),
    ]

    operations = [migrations.RunPython(seed_roles_and_assignments, migrations.RunPython.noop)]
