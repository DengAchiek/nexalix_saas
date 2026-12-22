from io import BytesIO
from tempfile import TemporaryDirectory

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.memberships.models import OrganizationMembership
from apps.permissions.services import assign_membership_role, ensure_default_roles
from apps.organizations.models import Organization

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class OrganizationManagementTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.other_user = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.client.force_login(self.owner)
        self.list_url = reverse("organizations:list")
        self.create_url = reverse("organizations:create")

        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

    @staticmethod
    def form_data(**overrides):
        data = {
            "name": "Bright Future Initiative",
            "organization_type": Organization.Type.NGO,
            "email": "office@brightfuture.example",
            "phone_number": "+254700000000",
            "physical_address": "Westlands, Nairobi",
            "country": "Kenya",
            "website": "https://brightfuture.example",
            "registration_details": "Registration number: NGO-12345",
        }
        data.update(overrides)
        return data

    @staticmethod
    def image_file(name="logo.png", image_format="PNG", size=(32, 32)):
        buffer = BytesIO()
        Image.new("RGB", size, color=(36, 87, 167)).save(buffer, format=image_format)
        content_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[image_format]
        return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)

    def create_organization(self, **overrides):
        organization = Organization.objects.create(
            created_by=self.owner,
            name=overrides.pop("name", "Bright Future Initiative"),
            organization_type=overrides.pop("organization_type", Organization.Type.NGO),
            **overrides,
        )
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(
            organization=organization,
            user=self.owner,
        )
        assign_membership_role(membership, roles["owner"])
        return organization

    def test_organization_pages_require_login(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(self.list_url),
            f"{reverse('accounts:login')}?next={self.list_url}",
        )
        self.assertRedirects(
            self.client.get(self.create_url),
            f"{reverse('accounts:login')}?next={self.create_url}",
        )

    def test_create_sets_authenticated_creator_and_default_status(self):
        response = self.client.post(
            self.create_url,
            self.form_data(created_by=self.other_user.pk, status=Organization.Status.SUSPENDED),
        )

        organization = Organization.objects.get(name="Bright Future Initiative")
        self.assertRedirects(
            response,
            reverse("organizations:detail", kwargs={"pk": organization.pk}),
        )
        self.assertEqual(organization.created_by, self.owner)
        self.assertEqual(organization.status, Organization.Status.ACTIVE)
        self.assertEqual(organization.organization_type, Organization.Type.NGO)
        self.assertEqual(organization.country, "Kenya")
        self.assertTrue(
            OrganizationMembership.objects.filter(
                organization=organization,
                user=self.owner,
                status=OrganizationMembership.Status.ACTIVE,
            ).exists()
        )

    def test_list_only_shows_organizations_created_by_signed_in_user(self):
        mine = self.create_organization()
        Organization.objects.create(
            created_by=self.other_user,
            name="Other Organization",
            organization_type=Organization.Type.SME,
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["organizations"]), [mine])
        self.assertContains(response, "Bright Future Initiative")
        self.assertNotContains(response, "Other Organization")

    def test_creator_can_view_and_update_organization(self):
        organization = self.create_organization()
        detail_url = reverse("organizations:detail", kwargs={"pk": organization.pk})
        update_url = reverse("organizations:update", kwargs={"pk": organization.pk})

        self.assertEqual(self.client.get(detail_url).status_code, 200)
        response = self.client.post(
            update_url,
            self.form_data(
                name="Bright Future Kenya",
                status=Organization.Status.CLOSED,
            ),
        )

        self.assertRedirects(response, detail_url)
        organization.refresh_from_db()
        self.assertEqual(organization.name, "Bright Future Kenya")
        self.assertEqual(organization.status, Organization.Status.ACTIVE)

    def test_other_user_cannot_access_organization_by_changing_uuid(self):
        organization = self.create_organization()
        detail_url = reverse("organizations:detail", kwargs={"pk": organization.pk})
        update_url = reverse("organizations:update", kwargs={"pk": organization.pk})
        self.client.force_login(self.other_user)

        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertEqual(self.client.get(update_url).status_code, 404)
        response = self.client.post(
            update_url,
            self.form_data(name="Taken over"),
        )
        self.assertEqual(response.status_code, 404)
        organization.refresh_from_db()
        self.assertEqual(organization.name, "Bright Future Initiative")

    def test_logo_upload_is_validated_and_stored_under_random_name(self):
        response = self.client.post(
            self.create_url,
            self.form_data(logo=self.image_file()),
        )

        organization = Organization.objects.get(name="Bright Future Initiative")
        self.assertRedirects(
            response,
            reverse("organizations:detail", kwargs={"pk": organization.pk}),
        )
        self.assertTrue(organization.logo.name.startswith("organizations/logos/"))
        self.assertNotEqual(organization.logo.name.rsplit("/", 1)[-1], "logo.png")
        self.assertTrue(organization.logo.storage.exists(organization.logo.name))
        page = self.client.get(reverse("organizations:detail", kwargs={"pk": organization.pk}))
        self.assertContains(page, f'src="/media/{organization.logo.name}"')

    def test_non_image_logo_is_rejected(self):
        response = self.client.post(
            self.create_url,
            self.form_data(
                logo=SimpleUploadedFile("logo.png", b"not an image", content_type="image/png")
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("logo", response.context["form"].errors)
        self.assertFalse(Organization.objects.exists())

    def test_logo_with_excessive_dimensions_is_rejected(self):
        response = self.client.post(
            self.create_url,
            self.form_data(logo=self.image_file(size=(4097, 1))),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("logo", response.context["form"].errors)
        self.assertFalse(Organization.objects.exists())

    def test_logo_replacement_deletes_previous_file(self):
        organization = self.create_organization(logo=self.image_file())
        previous_name = organization.logo.name
        update_url = reverse("organizations:update", kwargs={"pk": organization.pk})

        response = self.client.post(update_url, self.form_data(logo=self.image_file()))

        self.assertRedirects(
            response,
            reverse("organizations:detail", kwargs={"pk": organization.pk}),
        )
        organization.refresh_from_db()
        self.assertNotEqual(organization.logo.name, previous_name)
        self.assertFalse(organization.logo.storage.exists(previous_name))
        self.assertTrue(organization.logo.storage.exists(organization.logo.name))
