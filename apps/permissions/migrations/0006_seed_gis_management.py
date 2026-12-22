from django.db import migrations


GIS_PERMISSIONS = (
    ("create", "Add programme location records."),
    ("update", "Update programme location records."),
    ("delete", "Remove programme location records."),
)


def seed_gis_permissions(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    database = schema_editor.connection.alias
    roles = Role.objects.using(database).filter(key__in=["owner", "administrator", "manager"])
    for action, description in GIS_PERMISSIONS:
        permission, _ = Permission.objects.using(database).get_or_create(
            code=f"impact.gis.{action}",
            defaults={
                "product": "impact",
                "module": "gis",
                "action": action,
                "description": description,
            },
        )
        RolePermission.objects.using(database).bulk_create(
            [RolePermission(role_id=role_id, permission_id=permission.pk) for role_id in roles.values_list("id", flat=True)],
            ignore_conflicts=True,
        )


def unseed_gis_permissions(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Permission.objects.using(schema_editor.connection.alias).filter(
        code__in=[f"impact.gis.{action}" for action, _ in GIS_PERMISSIONS]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("permissions", "0005_seed_reporting_create")]
    operations = [migrations.RunPython(seed_gis_permissions, unseed_gis_permissions)]
