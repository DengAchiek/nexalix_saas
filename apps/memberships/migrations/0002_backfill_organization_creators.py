from django.db import migrations


def create_creator_memberships(apps, schema_editor):
    Organization = apps.get_model("organizations", "Organization")
    Membership = apps.get_model("memberships", "OrganizationMembership")
    database = schema_editor.connection.alias

    for organization in Organization.objects.using(database).iterator():
        Membership.objects.using(database).get_or_create(
            organization_id=organization.pk,
            user_id=organization.created_by_id,
            defaults={"status": "active"},
        )


class Migration(migrations.Migration):
    dependencies = [("memberships", "0001_initial")]

    operations = [migrations.RunPython(create_creator_memberships, migrations.RunPython.noop)]
