import csv
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.memberships.models import OrganizationMembership
from apps.organizations.models import Branch, Organization
from apps.permissions.services import assign_membership_role, ensure_default_roles

from .forms import TransactionForm
from .models import Expense, ExpenseCategory, Transaction
from .services import create_expense_category, create_transaction, reverse_transaction

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class BusinessFinanceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="finance-owner@example.com", password=PASSWORD)
        self.other_owner = User.objects.create_user(email="other-owner@example.com", password=PASSWORD)
        self.organization = self.make_organization("Bright Retail", self.owner)
        self.other_organization = self.make_organization("Other Retail", self.other_owner)
        self.branch = Branch.objects.create(
            organization=self.organization,
            business_profile=self.organization.business_profile,
            name="Central Branch",
            code="CENTRAL",
            city="Nairobi",
        )
        self.other_branch = Branch.objects.create(
            organization=self.other_organization,
            business_profile=self.other_organization.business_profile,
            name="Other Branch",
        )
        self.category = ExpenseCategory.objects.create(
            organization=self.organization,
            name="Transport",
        )
        self.other_category = ExpenseCategory.objects.create(
            organization=self.other_organization,
            name="Transport",
        )
        self.client.force_login(self.owner)
        self.list_url = reverse(
            "business_finance:list", kwargs={"organization_id": self.organization.pk}
        )

    @staticmethod
    def make_organization(name, owner, organization_type=Organization.Type.SME):
        organization = Organization.objects.create(
            created_by=owner,
            name=name,
            organization_type=organization_type,
        )
        if organization_type == Organization.Type.SME:
            from apps.organizations.models import BusinessProfile

            BusinessProfile.objects.create(organization=organization)
        roles = ensure_default_roles(organization)
        membership = OrganizationMembership.objects.create(organization=organization, user=owner)
        assign_membership_role(membership, roles["owner"])
        return organization

    def create_entry(self, *, kind=Transaction.Kind.INCOME, **overrides):
        values = {
            "kind": kind,
            "transaction_date": date(2026, 7, 1),
            "amount": Decimal("125.50"),
            "currency_code": "KES",
            "description": "Customer payment",
            "reference": "REF-001",
            "branch": self.branch,
            "expense_category": None,
            "payee_name": "",
            "receipt_reference": "",
            "notes": "",
        }
        values.update(overrides)
        return create_transaction(self.organization, values, actor=self.owner)

    def test_income_and_expense_create_ledger_and_expense_details_atomically(self):
        income = self.create_entry()
        expense = self.create_entry(
            kind=Transaction.Kind.EXPENSE,
            description="Taxi to supplier",
            expense_category=self.category,
            payee_name="City Taxi",
            receipt_reference="RCPT-10",
        )
        expense.refresh_from_db()
        self.assertEqual(income.organization, self.organization)
        self.assertEqual(income.kind, Transaction.Kind.INCOME)
        self.assertEqual(expense.kind, Transaction.Kind.EXPENSE)
        self.assertEqual(expense.expense_details.category, self.category)
        self.assertEqual(expense.expense_details.payee_name, "City Taxi")
        self.assertEqual(Expense.objects.count(), 1)

    def test_reversal_posts_opposite_entry_without_mutating_original(self):
        original = self.create_entry(
            kind=Transaction.Kind.EXPENSE,
            expense_category=self.category,
            description="Fuel",
        )
        reversal = reverse_transaction(original, actor=self.owner)
        original.refresh_from_db()
        self.assertEqual(original.kind, Transaction.Kind.EXPENSE)
        self.assertEqual(original.amount, Decimal("125.50"))
        self.assertEqual(reversal.kind, Transaction.Kind.INCOME)
        self.assertEqual(reversal.reversal_of, original)
        self.assertEqual(original.signed_amount + reversal.signed_amount, Decimal("0.00"))
        with self.assertRaisesMessage(ValidationError, "already been reversed"):
            reverse_transaction(original, actor=self.owner)
        with self.assertRaisesMessage(ValidationError, "cannot be edited"):
            original.amount = Decimal("99.00")
            original.save()

    def test_expense_category_is_organization_scoped_and_case_insensitive(self):
        with self.assertRaises(ValidationError):
            create_expense_category(self.organization, "transport", "Duplicate", self.owner)
        with self.assertRaises(ValidationError):
            self.create_entry(
                kind=Transaction.Kind.EXPENSE,
                branch=self.other_branch,
                expense_category=self.category,
            )
        with self.assertRaises(ValidationError):
            self.create_entry(
                kind=Transaction.Kind.EXPENSE,
                expense_category=self.other_category,
            )

    def test_expense_form_requires_category_and_normalizes_currency(self):
        form = TransactionForm(
            data={
                "kind": Transaction.Kind.EXPENSE,
                "transaction_date": "2026-07-01",
                "amount": "45.00",
                "currency_code": "kes",
                "description": "Office supplies",
                "expense_category": "",
                "branch": str(self.branch.pk),
                "reference": "",
                "payee_name": "",
                "receipt_reference": "",
                "notes": "",
            },
            organization=self.organization,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("expense_category", form.errors)

        form = TransactionForm(
            data={
                "kind": Transaction.Kind.INCOME,
                "transaction_date": "2026-07-01",
                "amount": "45.00",
                "currency_code": "kes",
                "description": "Sales income",
                "expense_category": "",
                "branch": str(self.branch.pk),
                "reference": "",
                "payee_name": "",
                "receipt_reference": "",
                "notes": "",
            },
            organization=self.organization,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["currency_code"], "KES")

    def test_filters_and_currency_totals_are_tenant_scoped(self):
        income = self.create_entry(description="Shop sale", amount=Decimal("250.00"))
        expense = self.create_entry(
            kind=Transaction.Kind.EXPENSE,
            description="Taxi receipt",
            expense_category=self.category,
            amount=Decimal("50.00"),
        )
        create_transaction(
            self.other_organization,
            {
                "kind": Transaction.Kind.INCOME,
                "transaction_date": date(2026, 7, 2),
                "amount": Decimal("999.00"),
                "currency_code": "USD",
                "description": "Other tenant income",
                "branch": self.other_branch,
                "expense_category": None,
            },
            actor=self.other_owner,
        )
        response = self.client.get(self.list_url, {"kind": "expense", "q": "taxi"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["transactions"]), [expense])
        self.assertContains(response, "50.00")
        self.assertNotContains(response, "Other tenant income")

        response = self.client.get(self.list_url)
        self.assertEqual(response.context["currency_totals"], [{
            "code": "KES",
            "income": Decimal("250.00"),
            "expense": Decimal("50.00"),
            "net": Decimal("200.00"),
        }])
        self.assertEqual(income.organization, self.organization)

    def test_csv_export_honors_filters_and_neutralizes_formulas(self):
        self.create_entry(description="=HYPERLINK(\"https://bad.example\")")
        self.create_entry(description="Ordinary income")
        create_transaction(
            self.other_organization,
            {
                "kind": Transaction.Kind.INCOME,
                "transaction_date": date(2026, 7, 2),
                "amount": Decimal("10.00"),
                "currency_code": "KES",
                "description": "Private other tenant row",
            },
            actor=self.other_owner,
        )
        export_url = reverse(
            "business_finance:export", kwargs={"organization_id": self.organization.pk}
        )
        response = self.client.get(export_url, {"q": "income"})
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(StringIO(response.content.decode("utf-8"))))
        self.assertEqual(rows[0][0], "Date")
        self.assertIn("Ordinary income", [row[8] for row in rows])
        self.assertNotIn("Private other tenant row", str(rows))

        response = self.client.get(export_url)
        rows = list(csv.reader(StringIO(response.content.decode("utf-8"))))
        self.assertIn("'=HYPERLINK(\"https://bad.example\")", [row[8] for row in rows])

    def test_owner_can_create_expense_category_and_transaction_from_ui(self):
        category_url = reverse(
            "business_finance:category_create", kwargs={"organization_id": self.organization.pk}
        )
        response = self.client.post(category_url, {
            "name": "Utilities",
            "description": "Power and water",
            "is_active": "on",
        })
        self.assertRedirects(
            response,
            reverse("business_finance:categories", kwargs={"organization_id": self.organization.pk}),
        )
        category = ExpenseCategory.objects.get(organization=self.organization, name="Utilities")

        create_url = reverse("business_finance:create", kwargs={"organization_id": self.organization.pk})
        response = self.client.post(create_url, {
            "kind": Transaction.Kind.EXPENSE,
            "transaction_date": "2026-07-01",
            "amount": "62.25",
            "currency_code": "KES",
            "description": "Power bill",
            "reference": "BILL-1",
            "branch": str(self.branch.pk),
            "expense_category": str(category.pk),
            "payee_name": "Power Co",
            "receipt_reference": "REC-1",
            "notes": "July",
        })
        entry = Transaction.objects.get(description="Power bill")
        self.assertRedirects(
            response,
            reverse(
                "business_finance:transaction_detail",
                kwargs={"organization_id": self.organization.pk, "transaction_id": entry.pk},
            ),
        )
        self.assertEqual(entry.expense_details.category, category)

    def test_category_can_be_renamed_or_deactivated_without_moving_tenants(self):
        url = reverse(
            "business_finance:category_update",
            kwargs={"organization_id": self.organization.pk, "category_id": self.category.pk},
        )
        response = self.client.post(url, {"name": "Local travel", "description": "Transport costs"})
        self.assertRedirects(
            response,
            reverse("business_finance:categories", kwargs={"organization_id": self.organization.pk}),
        )
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Local travel")
        self.assertFalse(self.category.is_active)
        with self.assertRaises(ValidationError):
            self.create_entry(
                kind=Transaction.Kind.EXPENSE,
                expense_category=self.category,
            )

    def test_viewer_can_read_but_not_create_or_reverse(self):
        entry = self.create_entry()
        viewer = User.objects.create_user(email="finance-viewer@example.com", password=PASSWORD)
        roles = ensure_default_roles(self.organization)
        membership = OrganizationMembership.objects.create(organization=self.organization, user=viewer)
        assign_membership_role(membership, roles["viewer"])
        self.client.force_login(viewer)

        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        create_url = reverse("business_finance:create", kwargs={"organization_id": self.organization.pk})
        reverse_url = reverse(
            "business_finance:transaction_reverse",
            kwargs={"organization_id": self.organization.pk, "transaction_id": entry.pk},
        )
        self.assertEqual(self.client.get(create_url).status_code, 403)
        self.assertEqual(self.client.post(reverse_url).status_code, 403)
        with self.assertRaises(PermissionDenied):
            reverse_transaction(entry, actor=viewer)

    def test_cross_tenant_and_non_sme_routes_return_not_found(self):
        other_entry = create_transaction(
            self.other_organization,
            {
                "kind": Transaction.Kind.INCOME,
                "transaction_date": date(2026, 7, 2),
                "amount": Decimal("5.00"),
                "currency_code": "KES",
                "description": "Other income",
            },
            actor=self.other_owner,
        )
        detail_url = reverse(
            "business_finance:transaction_detail",
            kwargs={"organization_id": self.organization.pk, "transaction_id": other_entry.pk},
        )
        ngo = self.make_organization("NGO", self.owner, Organization.Type.NGO)
        ngo_url = reverse("business_finance:list", kwargs={"organization_id": ngo.pk})
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertEqual(self.client.get(ngo_url).status_code, 404)

