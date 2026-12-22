from django.db import migrations


def create_sme_profiles(apps, schema_editor):
    Organization = apps.get_model("organizations", "Organization")
    BusinessProfile = apps.get_model("organizations", "BusinessProfile")
    organization_ids = Organization.objects.filter(
        organization_type="sme"
    ).values_list("pk", flat=True)
    BusinessProfile.objects.bulk_create(
        [BusinessProfile(organization_id=organization_id) for organization_id in organization_ids],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("organizations", "0002_businessprofile_branch"),
    ]

    operations = [
        migrations.RunPython(create_sme_profiles, migrations.RunPython.noop),
    ]
