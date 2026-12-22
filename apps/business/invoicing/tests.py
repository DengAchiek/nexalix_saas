from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.business.customers.models import Customer
from apps.business.finance.models import Transaction
from apps.business.finance.services import reverse_transaction
from apps.memberships.models import OrganizationMembership
from apps.organizations.models import BusinessProfile, Organization
from apps.permissions.services import assign_membership_role, ensure_default_roles

from .models import Invoice, InvoiceItem, Payment
from .services import create_invoice, issue_invoice, record_payment, update_invoice_draft

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class BusinessInvoicingTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="invoice-owner@example.com", password=PASSWORD)
        self.other_owner = User.objects.create_user(email="invoice-other@example.com", password=PASSWORD)
        self.organization = self.make_organization("Bright Retail", self.owner)
        self.other_organization = self.make_organization("Other Retail", self.other_owner)
        self.customer = Customer.objects.create(
            organization=self.organization,
            name="Sample Customer",
            email="billing@example.com",
            billing_address="1 Market Street",
            city="Nairobi",
            country="Kenya",
        )
        self.other_customer = Customer.objects.create(
            organization=self.other_organization, name="Other Customer"
        )
        self.client.force_login(self.owner)

    @staticmethod
    def make_organization(name, owner):
        organization = Organization.objects.create(
            created_by=owner,
            name=name,
            organization_type=Organization.Type.SME,
        )
        BusinessProfile.objects.create(organization=organization)
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(organization=organization, user=owner)
        assign_membership_role(membership, roles["owner"])
        return organization

    def make_invoice(self, *, customer=None, organization=None, item_values=None, actor=None, **overrides):
        organization = organization or self.organization
        customer = customer or self.customer
        values = {
            "customer": customer,
            "branch": None,
            "currency_code": "KES",
            "due_date": date.today() + timedelta(days=14),
            "notes": "Thanks for your business.",
        }
        values.update(overrides)
        items = item_values or [{
            "description": "Consulting",
            "quantity": Decimal("2.500"),
            "unit_price": Decimal("100.00"),
            "discount_rate": Decimal("10.00"),
            "tax_rate": Decimal("16.00"),
        }]
        return create_invoice(organization, values, items, actor or self.owner)

    def test_invoice_totals_snapshot_and_numbering_are_organization_scoped(self):
        invoice = self.make_invoice()
        self.assertEqual(invoice.invoice_number, "000001")
        self.assertEqual(invoice.customer_name, "Sample Customer")
        self.assertEqual(invoice.subtotal, Decimal("250.00"))
        self.assertEqual(invoice.discount_total, Decimal("25.00"))
        self.assertEqual(invoice.tax_total, Decimal("36.00"))
        self.assertEqual(invoice.total_amount, Decimal("261.00"))
        other_invoice = self.make_invoice(
            organization=self.other_organization,
            customer=self.other_customer,
            actor=self.other_owner,
            item_values=[{
                "description": "Service", "quantity": Decimal("1.000"),
                "unit_price": Decimal("50.00"), "discount_rate": Decimal("0"),
                "tax_rate": None,
            }],
        )
        self.assertEqual(other_invoice.invoice_number, "000001")
        self.assertEqual(other_invoice.tax_total, Decimal("0.00"))

    def test_foreign_customer_cannot_be_used(self):
        with self.assertRaises(ValidationError):
            self.make_invoice(customer=self.other_customer)
        self.assertFalse(Invoice.objects.exists())

    def test_draft_update_replaces_items_and_issued_invoice_is_frozen(self):
        invoice = self.make_invoice()
        update_invoice_draft(
            invoice.pk,
            self.organization,
            {
                "customer": self.customer,
                "branch": None,
                "currency_code": "KES",
                "due_date": date.today() + timedelta(days=30),
                "notes": "Updated note",
            },
            [{
                "description": "Updated service", "quantity": Decimal("1.000"),
                "unit_price": Decimal("500.00"), "discount_rate": Decimal("0"),
                "tax_rate": None,
            }],
            self.owner,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.total_amount, Decimal("500.00"))
        self.assertEqual(invoice.items.get().description, "Updated service")
        issue_invoice(invoice.pk, self.organization, self.owner)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.ISSUED)
        with self.assertRaises(ValidationError):
            update_invoice_draft(
                invoice.pk, self.organization,
                {"customer": self.customer, "branch": None, "currency_code": "KES", "due_date": date.today(), "notes": ""},
                [{"description": "Changed", "quantity": Decimal("1"), "unit_price": Decimal("1"), "discount_rate": Decimal("0"), "tax_rate": None}],
                self.owner,
            )

    def test_partial_and_full_payments_post_matching_income_entries(self):
        invoice = self.make_invoice()
        issue_invoice(invoice.pk, self.organization, self.owner)
        first = record_payment(
            invoice.pk,
            self.organization,
            {"amount": Decimal("100.00"), "payment_date": date.today(), "method": Payment.Method.MOBILE_MONEY, "reference": "TX-1", "notes": ""},
            self.owner,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PARTIALLY_PAID)
        self.assertEqual(invoice.balance_due, Decimal("161.00"))
        self.assertEqual(first.transaction.kind, Transaction.Kind.INCOME)
        self.assertEqual(first.transaction.amount, first.amount)
        self.assertEqual(first.transaction.currency_code, invoice.currency_code)
        second = record_payment(
            invoice.pk,
            self.organization,
            {"amount": Decimal("161.00"), "payment_date": date.today(), "method": Payment.Method.BANK_TRANSFER, "reference": "TX-2", "notes": ""},
            self.owner,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        self.assertEqual(invoice.balance_due, Decimal("0.00"))
        self.assertEqual(Payment.objects.filter(invoice=invoice).count(), 2)
        self.assertEqual(Transaction.objects.filter(invoice_payment__invoice=invoice).count(), 2)
        self.assertEqual(second.invoice_id, invoice.pk)

    def test_overpayment_is_rejected_without_posting_a_ledger_entry(self):
        invoice = self.make_invoice()
        issue_invoice(invoice.pk, self.organization, self.owner)
        transaction_count = Transaction.objects.count()
        with self.assertRaises(ValidationError):
            record_payment(
                invoice.pk,
                self.organization,
                {"amount": Decimal("262.00"), "payment_date": date.today(), "method": Payment.Method.CASH, "reference": "", "notes": ""},
                self.owner,
            )
        self.assertEqual(Transaction.objects.count(), transaction_count)
        self.assertFalse(Payment.objects.filter(invoice=invoice).exists())

    def test_reversing_a_payment_reopens_the_invoice_balance(self):
        invoice = self.make_invoice()
        issue_invoice(invoice.pk, self.organization, self.owner)
        payment = record_payment(
            invoice.pk,
            self.organization,
            {"amount": Decimal("261.00"), "payment_date": date.today(), "method": Payment.Method.CASH, "reference": "", "notes": ""},
            self.owner,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        ledger_url = reverse(
            "business_finance:transaction_detail",
            kwargs={"organization_id": self.organization.pk, "transaction_id": payment.transaction_id},
        )
        self.assertContains(self.client.get(ledger_url), invoice.invoice_number)
        reversal = reverse_transaction(payment.transaction, self.owner)
        payment.refresh_from_db()
        invoice.refresh_from_db()
        self.assertEqual(payment.reversal_transaction_id, reversal.pk)
        self.assertEqual(invoice.status, Invoice.Status.ISSUED)
        self.assertEqual(invoice.balance_due, Decimal("261.00"))

    def test_due_invoice_displays_as_overdue(self):
        invoice = self.make_invoice(due_date=date.today() - timedelta(days=1))
        issue_invoice(invoice.pk, self.organization, self.owner)
        invoice.refresh_from_db()
        self.assertEqual(invoice.display_status, "Overdue")

    def test_invoice_pages_are_tenant_scoped_and_pdf_downloads(self):
        invoice = self.make_invoice()
        issue_invoice(invoice.pk, self.organization, self.owner)
        list_response = self.client.get(reverse("business_invoicing:list", kwargs={"organization_id": self.organization.pk}))
        self.assertContains(list_response, invoice.invoice_number)
        pdf_response = self.client.get(reverse("business_invoicing:pdf", kwargs={"organization_id": self.organization.pk, "invoice_id": invoice.pk}))
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF-1.4"))
        not_found = self.client.get(reverse("business_invoicing:detail", kwargs={"organization_id": self.organization.pk, "invoice_id": "00000000-0000-0000-0000-000000000000"}))
        self.assertEqual(not_found.status_code, 404)

    def test_invoice_editor_detail_and_payment_forms_render(self):
        organization_kwargs = {"organization_id": self.organization.pk}
        create_url = reverse("business_invoicing:create", kwargs=organization_kwargs)
        self.assertEqual(self.client.get(create_url).status_code, 200)
        response = self.client.post(create_url, {
            "customer": str(self.customer.pk),
            "branch": "",
            "currency_code": "KES",
            "due_date": (date.today() + timedelta(days=10)).isoformat(),
            "notes": "Submitted from the editor",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Web design",
            "items-0-quantity": "1",
            "items-0-unit_price": "1000.00",
            "items-0-discount_rate": "0",
            "items-0-tax_rate": "",
            "items-0-DELETE": "",
        })
        self.assertEqual(response.status_code, 302)
        invoice = Invoice.objects.get()
        detail_url = reverse("business_invoicing:detail", kwargs={**organization_kwargs, "invoice_id": invoice.pk})
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        issue_invoice(invoice.pk, self.organization, self.owner)
        payment_url = reverse("business_invoicing:payment_create", kwargs={**organization_kwargs, "invoice_id": invoice.pk})
        self.assertEqual(self.client.get(payment_url).status_code, 200)

    def test_user_without_create_permission_cannot_create_invoice(self):
        staff = User.objects.create_user(email="invoice-staff@example.com", password=PASSWORD)
        roles = ensure_default_roles(self.organization)
        membership = OrganizationMembership.objects.create(organization=self.organization, user=staff)
        assign_membership_role(membership, roles["viewer"])
        with self.assertRaises(PermissionDenied):
            create_invoice(
                self.organization,
                {"customer": self.customer, "branch": None, "currency_code": "KES", "due_date": date.today(), "notes": ""},
                [{"description": "Item", "quantity": Decimal("1"), "unit_price": Decimal("10"), "discount_rate": Decimal("0"), "tax_rate": None}],
                staff,
            )

