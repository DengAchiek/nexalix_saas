import uuid

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone
import django.db.models.deletion


def assign_account_types_and_create_personal_workspaces(apps, schema_editor):
    alias = schema_editor.connection.alias
    User = apps.get_model("accounts", "User")
    Membership = apps.get_model("memberships", "OrganizationMembership")
    Invitation = apps.get_model("memberships", "OrganizationInvitation")
    PersonalWorkspace = apps.get_model("accounts", "PersonalWorkspace")

    for user in User.objects.using(alias).all().iterator():
        account_type = (
            Membership.objects.using(alias)
            .filter(
                user_id=user.pk,
                status="active",
                organization__status="active",
            )
            .order_by("joined_at", "id")
            .values_list("organization__organization_type", flat=True)
            .first()
        )
        if account_type not in {"sme", "ngo"}:
            account_type = "personal"
        User.objects.using(alias).filter(pk=user.pk).update(account_type=account_type)

        if not user.is_staff:
            Membership.objects.using(alias).filter(
                user_id=user.pk,
                status="active",
            ).exclude(organization__organization_type=account_type).update(status="removed")
            Invitation.objects.using(alias).filter(
                email__iexact=user.email,
                accepted_at__isnull=True,
                revoked_at__isnull=True,
            ).exclude(organization__organization_type=account_type).update(
                revoked_at=timezone.now()
            )

        if account_type == "personal":
            display_name = " ".join(part for part in [user.first_name, user.last_name] if part)
            owner_name = display_name or user.email
            PersonalWorkspace.objects.using(alias).get_or_create(
                user_id=user.pk,
                defaults={"name": f"{owner_name}'s Personal Workspace"},
            )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_userprofile"),
        ("memberships", "0004_organizationinvitation_role_and_more"),
        ("organizations", "0003_create_business_profiles"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="account_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("personal", "Personal"),
                    ("sme", "SME business"),
                    ("ngo", "NGO / Organization"),
                ],
                max_length=8,
                null=True,
            ),
        ),
        migrations.CreateModel(
            name="PersonalWorkspace",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("name", models.CharField(max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="personal_workspace",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.RunPython(
            assign_account_types_and_create_personal_workspaces,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="user",
            name="account_type",
            field=models.CharField(
                choices=[
                    ("personal", "Personal"),
                    ("sme", "SME business"),
                    ("ngo", "NGO / Organization"),
                ],
                default="personal",
                max_length=8,
            ),
        ),
    ]
