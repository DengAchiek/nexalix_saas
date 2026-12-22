from django.db import migrations


def add_report_generation_permission(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    permission, _ = Permission.objects.get_or_create(
        code="impact.reporting.create",
        defaults={
            "product": "impact",
            "module": "reporting",
            "action": "create",
            "description": "Create programme performance report snapshots.",
        },
    )
    role_ids = Role.objects.filter(key__in=["owner", "administrator", "manager"]).values_list("id", flat=True)
    RolePermission.objects.bulk_create(
        [RolePermission(role_id=role_id, permission_id=permission.pk) for role_id in role_ids],
        ignore_conflicts=True,
    )


def remove_report_generation_permission(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Permission.objects.filter(code="impact.reporting.create").delete()


class Migration(migrations.Migration):
    dependencies = [("permissions", "0004_restrict_audit_permissions")]
    operations = [
        migrations.RunPython(add_report_generation_permission, remove_report_generation_permission),
    ]
