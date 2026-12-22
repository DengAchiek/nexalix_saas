import csv
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.memberships.models import OrganizationMembership
from apps.organizations.models import Organization
from apps.permissions.services import assign_membership_role, ensure_default_roles

from .models import Customer, CustomerEvent

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class CustomerManagementTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.other_owner = User.objects.create_user(email="other-owner@example.com", password=PASSWORD)
        self.organization = self.make_organization("Bright Retail", self.owner)
        self.other_organization = self.make_organization("Other Retail", self.other_owner)
        self.customer = Customer.objects.create(
            organization=self.organization,
            name="Amina Stores",
            customer_type=Customer.CustomerType.BUSINESS,
            email="AMINA@example.com",
            phone_number="+254700000001",
            category="Wholesale",
            city="Nairobi",
            status=Customer.Status.ACTIVE,
        )
        self.client.force_login(self.owner)
        self.list_url = reverse(
            "business_customers:list", kwargs={"organization_id": self.organization.pk}
        )

    @staticmethod
    def make_organization(name, owner, organization_type=Organization.Type.SME):
        organization = Organization.objects.create(
            created_by=owner,
            name=name,
            organization_type=organization_type,
        )
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(organization=organization, user=owner)
        assign_membership_role(membership, roles["owner"])
        return organization

    @staticmethod
    def customer_form_data(**overrides):
        data = {
            "name": "New Customer Ltd",
            "customer_type": Customer.CustomerType.BUSINESS,
            "email": "CONTACT@NEW-CUSTOMER.EXAMPLE",
            "phone_number": "+254700000002",
            "category": "Retail",
            "tax_identifier": "TAX-20",
            "website": "https://new-customer.example",
            "billing_address": "1 Market Road",
            "city": "Nairobi",
            "country": "Kenya",
            "notes": "Preferred delivery on weekdays.",
            "status": Customer.Status.ACTIVE,
        }
        data.update(overrides)
        return data

    def test_search_and_filters_only_show_customers_from_the_requested_tenant(self):
        Customer.objects.create(
            organization=self.other_organization,
            name="Hidden Tenant Customer",
            email="hidden@example.com",
        )
        inactive = Customer.objects.create(
            organization=self.organization,
            name="Inactive Cafe",
            category="Retail",
            status=Customer.Status.INACTIVE,
        )

        response = self.client.get(self.list_url, {"q": "amina", "status": "active"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Amina Stores")
        self.assertNotContains(response, "Inactive Cafe")
        self.assertNotContains(response, "Hidden Tenant Customer")

        response = self.client.get(self.list_url, {"category": "retail", "status": "inactive"})
        self.assertEqual(list(response.context["customers"]), [inactive])

    def test_owner_can_create_customer_and_history_records_actor(self):
        response = self.client.post(
            reverse("business_customers:create", kwargs={"organization_id": self.organization.pk}),
            self.customer_form_data(),
        )
        customer = Customer.objects.get(name="New Customer Ltd")
        self.assertRedirects(
            response,
            reverse(
                "business_customers:detail",
                kwargs={"organization_id": self.organization.pk, "customer_id": customer.pk},
            ),
        )
        self.assertEqual(customer.organization, self.organization)
        self.assertEqual(customer.email, "contact@new-customer.example")
        event = customer.history.get()
        self.assertEqual(event.action, CustomerEvent.Action.CREATED)
        self.assertEqual(event.actor, self.owner)

    def test_customer_update_records_changed_fields_without_old_values(self):
        url = reverse(
            "business_customers:update",
            kwargs={"organization_id": self.organization.pk, "customer_id": self.customer.pk},
        )
        response = self.client.post(url, {
            "name": "Amina Stores East",
            "customer_type": self.customer.customer_type,
            "email": self.customer.email,
            "phone_number": self.customer.phone_number,
            "category": self.customer.category,
            "tax_identifier": self.customer.tax_identifier,
            "website": self.customer.website,
            "billing_address": self.customer.billing_address,
            "city": self.customer.city,
            "country": self.customer.country,
            "notes": self.customer.notes,
            "status": self.customer.status,
        })
        self.assertRedirects(
            response,
            reverse(
                "business_customers:detail",
                kwargs={"organization_id": self.organization.pk, "customer_id": self.customer.pk},
            ),
        )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.name, "Amina Stores East")
        event = self.customer.history.get(action=CustomerEvent.Action.UPDATED)
        self.assertEqual(event.changed_fields, ["name"])
        self.assertNotIn("Amina Stores", str(event.changed_fields))

    def test_cross_tenant_detail_and_edit_ids_return_not_found(self):
        other_customer = Customer.objects.create(
            organization=self.other_organization,
            name="Other Tenant Customer",
        )
        for route_name in ("detail", "update"):
            url = reverse(
                f"business_customers:{route_name}",
                kwargs={"organization_id": self.organization.pk, "customer_id": other_customer.pk},
            )
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_viewer_can_read_and_export_but_cannot_create_or_edit(self):
        viewer = User.objects.create_user(email="viewer@example.com", password=PASSWORD)
        roles = ensure_default_roles(self.organization)
        membership = OrganizationMembership.objects.create(organization=self.organization, user=viewer)
        assign_membership_role(membership, roles["viewer"])
        self.client.force_login(viewer)

        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        export_url = reverse(
            "business_customers:export", kwargs={"organization_id": self.organization.pk}
        )
        self.assertEqual(self.client.get(export_url).status_code, 200)
        create_url = reverse(
            "business_customers:create", kwargs={"organization_id": self.organization.pk}
        )
        edit_url = reverse(
            "business_customers:update",
            kwargs={"organization_id": self.organization.pk, "customer_id": self.customer.pk},
        )
        self.assertEqual(self.client.get(create_url).status_code, 403)
        self.assertEqual(self.client.get(edit_url).status_code, 403)

    def test_csv_export_respects_tenant_and_prevents_formula_injection(self):
        Customer.objects.create(
            organization=self.organization,
            name="=HYPERLINK(\"https://bad.example\")",
            category="+IMPORT",
        )
        Customer.objects.create(
            organization=self.other_organization,
            name="Do not export this",
        )
        response = self.client.get(
            reverse("business_customers:export", kwargs={"organization_id": self.organization.pk})
        )
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        rows = list(csv.reader(StringIO(response.content.decode("utf-8"))))
        self.assertEqual(rows[0][0], "Name")
        self.assertIn("'=HYPERLINK(\"https://bad.example\")", [row[0] for row in rows])
        self.assertNotIn("Do not export this", str(rows))

    def test_customer_history_is_append_only(self):
        event = CustomerEvent.objects.create(
            organization=self.organization,
            customer=self.customer,
            actor=self.owner,
            action=CustomerEvent.Action.CREATED,
        )
        event.changed_fields = ["name"]
        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()

    def test_customer_cannot_be_moved_to_another_organization(self):
        self.customer.organization = self.other_organization
        with self.assertRaises(ValidationError):
            self.customer.save()
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.organization, self.organization)

    def test_customer_routes_reject_non_sme_organizations(self):
        ngo = self.make_organization("Development NGO", self.owner, Organization.Type.NGO)
        url = reverse("business_customers:list", kwargs={"organization_id": ngo.pk})
        self.assertEqual(self.client.get(url).status_code, 404)

