from django.db import migrations


def restrict_audit_permissions(apps, schema_editor):
    RolePermission = apps.get_model("permissions", "RolePermission")
    database = schema_editor.connection.alias
    RolePermission.objects.using(database).filter(
        role__key__in=["staff", "viewer"],
        role__permissions__code="platform.audit.view",
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("permissions", "0003_alter_permission_code")]

    operations = [
        migrations.RunPython(restrict_audit_permissions, migrations.RunPython.noop)
    ]
