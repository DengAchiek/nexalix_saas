from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.memberships.models import OrganizationMembership
from apps.permissions.services import assign_membership_role, ensure_default_roles

from apps.organizations.forms import BranchForm, OrganizationForm
from apps.organizations.models import Branch, BusinessProfile, Organization

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class SMEBusinessSetupTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="sme-owner@example.com", password=PASSWORD)
        self.other_owner = User.objects.create_user(email="other-owner@example.com", password=PASSWORD)
        self.sme = self.create_organization("Bright Retail", self.owner, Organization.Type.SME)
        self.other_sme = self.create_organization("Other Retail", self.other_owner, Organization.Type.SME)
        self.ngo = self.create_organization("Bright NGO", self.owner, Organization.Type.NGO)
        self.profile = BusinessProfile.objects.create(organization=self.sme)
        self.other_profile = BusinessProfile.objects.create(organization=self.other_sme)
        self.client.force_login(self.owner)

    @staticmethod
    def create_organization(name, user, organization_type):
        organization = Organization.objects.create(
            created_by=user,
            name=name,
            organization_type=organization_type,
        )
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(organization=organization, user=user)
        assign_membership_role(membership, roles["owner"])
        return organization

    def test_business_profile_accepts_confirmed_currency_and_optional_fiscal_month(self):
        url = reverse("organizations:business_profile", kwargs={"organization_id": self.sme.pk})
        response = self.client.post(
            url,
            {
                "trading_name": "Bright Retail Shop",
                "industry": "Retail",
                "tax_identifier": "KRA-123",
                "currency_code": "kes",
                "fiscal_year_start_month": "7",
            },
        )
        self.assertRedirects(response, url)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.currency_code, "KES")
        self.assertEqual(self.profile.fiscal_year_start_month, 7)

    def test_sme_creation_creates_its_business_profile(self):
        response = self.client.post(
            reverse("organizations:create"),
            {
                "name": "New SME",
                "organization_type": Organization.Type.SME,
                "email": "",
                "phone_number": "",
                "physical_address": "",
                "country": "",
                "website": "",
                "registration_details": "",
            },
        )
        organization = Organization.objects.get(name="New SME")
        self.assertRedirects(
            response,
            reverse("organizations:detail", kwargs={"pk": organization.pk}),
        )
        self.assertTrue(BusinessProfile.objects.filter(organization=organization).exists())

    def test_organization_product_type_cannot_be_changed_after_creation(self):
        form = OrganizationForm(
            data={
                "name": self.sme.name,
                "organization_type": Organization.Type.NGO,
                "email": "",
                "phone_number": "",
                "physical_address": "",
                "country": "",
                "website": "",
                "registration_details": "",
            },
            instance=self.sme,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("organization_type", form.errors)
        self.sme.refresh_from_db()
        self.assertEqual(self.sme.organization_type, Organization.Type.SME)

    def test_branch_creation_and_listing_are_scoped_to_the_sme(self):
        other_branch = Branch.objects.create(
            organization=self.other_sme,
            business_profile=self.other_profile,
            name="Other branch",
            code="OTHER",
        )
        create_url = reverse("organizations:branch_create", kwargs={"organization_id": self.sme.pk})
        response = self.client.post(
            create_url,
            {
                "name": "Westlands",
                "code": "WST",
                "email": "westlands@example.com",
                "phone_number": "+254700000000",
                "address": "Westlands Road",
                "city": "Nairobi",
                "country": "Kenya",
                "is_headquarters": "on",
                "status": Branch.Status.ACTIVE,
            },
        )
        self.assertRedirects(
            response,
            reverse("organizations:branches", kwargs={"organization_id": self.sme.pk}),
        )
        branch = Branch.objects.get(organization=self.sme, code="WST")
        self.assertEqual(branch.business_profile, self.profile)
        self.assertTrue(branch.is_headquarters)
        list_response = self.client.get(
            reverse("organizations:branches", kwargs={"organization_id": self.sme.pk})
        )
        self.assertContains(list_response, "Westlands")
        self.assertNotContains(list_response, "Other branch")
        self.assertEqual(other_branch.organization, self.other_sme)

    def test_branch_code_and_headquarters_are_unique_per_organization(self):
        Branch.objects.create(
            organization=self.sme,
            business_profile=self.profile,
            name="Main",
            code="MAIN",
            is_headquarters=True,
        )
        form = BranchForm(
            data={
                "name": "Duplicate",
                "code": "main",
                "is_headquarters": "on",
                "status": Branch.Status.ACTIVE,
            },
            organization=self.sme,
            business_profile=self.profile,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("code", form.errors)
        self.assertIn("is_headquarters", form.errors)

    def test_cross_tenant_and_non_sme_routes_are_not_found(self):
        branch = Branch.objects.create(
            organization=self.other_sme,
            business_profile=self.other_profile,
            name="Other branch",
            code="OTHER",
        )
        other_branch_url = reverse(
            "organizations:branch_update",
            kwargs={"organization_id": self.sme.pk, "branch_id": branch.pk},
        )
        ngo_url = reverse("organizations:business_profile", kwargs={"organization_id": self.ngo.pk})
        self.assertEqual(self.client.get(other_branch_url).status_code, 404)
        self.assertEqual(self.client.get(ngo_url).status_code, 404)

    def test_branch_requires_organization_update_permission(self):
        viewer = User.objects.create_user(email="viewer@example.com", password=PASSWORD)
        roles = ensure_default_roles(self.sme)
        membership = OrganizationMembership.objects.create(organization=self.sme, user=viewer)
        assign_membership_role(membership, roles["viewer"])
        self.client.force_login(viewer)
        url = reverse("organizations:branches", kwargs={"organization_id": self.sme.pk})
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_business_profile_and_branch_reject_ngo_organizations(self):
        with self.assertRaises(ValidationError):
            BusinessProfile(organization=self.ngo).save()
        with self.assertRaises(ValidationError):
            Branch(
                organization=self.ngo,
                business_profile=self.profile,
                name="Invalid branch",
            ).save()

