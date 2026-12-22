"""Finance entry, category and ledger filter forms."""
from django import forms
from django.core.validators import RegexValidator
from django.utils import timezone

from apps.accounts.forms import BootstrapFormMixin
from apps.organizations.models import Branch, BusinessProfile

from .models import ExpenseCategory, Transaction


class ExpenseCategoryForm(BootstrapFormMixin, forms.Form):
    name = forms.CharField(max_length=100, label="Category name")
    description = forms.CharField(max_length=255, required=False, label="Description")
    is_active = forms.BooleanField(required=False, initial=True, label="Available for new expenses")

    def __init__(self, *args, organization, category=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.category = category
        self._style_fields()

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        existing = ExpenseCategory.objects.filter(
            organization=self.organization,
            name__iexact=name,
        )
        if self.category:
            existing = existing.exclude(pk=self.category.pk)
        if existing.exists():
            raise forms.ValidationError("A category with this name already exists.")
        return name

    def clean_description(self):
        return self.cleaned_data["description"].strip()


class TransactionForm(BootstrapFormMixin, forms.Form):
    kind = forms.ChoiceField(choices=Transaction.Kind.choices, label="Transaction type")
    transaction_date = forms.DateField(
        label="Date",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    amount = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=0.01,
        label="Amount",
        widget=forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
    )
    currency_code = forms.CharField(
        max_length=3,
        label="Currency code",
        validators=[RegexValidator(r"^[A-Za-z]{3}$", "Enter a three-letter currency code, for example KES.")],
        help_text="Enter the currency for this entry. No default is assumed if one is not configured.",
    )
    description = forms.CharField(max_length=255, label="Description")
    reference = forms.CharField(max_length=80, required=False, label="Reference")
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(),
        required=False,
        empty_label="Organization-wide",
    )
    expense_category = forms.ModelChoiceField(
        queryset=ExpenseCategory.objects.none(),
        required=False,
        label="Expense category",
        empty_label="Select a category",
    )
    payee_name = forms.CharField(max_length=160, required=False, label="Payee")
    receipt_reference = forms.CharField(max_length=80, required=False, label="Receipt reference")
    notes = forms.CharField(
        max_length=2000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Expense-specific note. Leave expense-only fields blank for income.",
    )

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["branch"].queryset = Branch.objects.filter(
            organization=organization,
            status=Branch.Status.ACTIVE,
        )
        self.fields["expense_category"].queryset = ExpenseCategory.objects.filter(
            organization=organization,
            is_active=True,
        )
        self.fields["transaction_date"].initial = timezone.localdate()
        try:
            profile = organization.business_profile
        except BusinessProfile.DoesNotExist:
            profile = None
        if profile and profile.currency_code:
            self.fields["currency_code"].initial = profile.currency_code
        self._style_fields()

    def clean_currency_code(self):
        return self.cleaned_data["currency_code"].strip().upper()

    def clean_description(self):
        return self.cleaned_data["description"].strip()

    def clean_reference(self):
        return self.cleaned_data["reference"].strip()

    def clean_payee_name(self):
        return self.cleaned_data["payee_name"].strip()

    def clean_receipt_reference(self):
        return self.cleaned_data["receipt_reference"].strip()

    def clean_notes(self):
        return self.cleaned_data["notes"].strip()

    def clean(self):
        cleaned_data = super().clean()
        kind = cleaned_data.get("kind")
        category = cleaned_data.get("expense_category")
        expense_values = (
            cleaned_data.get("payee_name"),
            cleaned_data.get("receipt_reference"),
            cleaned_data.get("notes"),
        )
        if kind == Transaction.Kind.EXPENSE and category is None:
            self.add_error("expense_category", "Choose a category for this expense.")
        if kind == Transaction.Kind.INCOME:
            if category is not None:
                self.add_error("expense_category", "Income entries do not use expense categories.")
            if any(expense_values):
                self.add_error(None, "Payee, receipt and notes fields are for expense entries only.")
        return cleaned_data


class TransactionFilterForm(BootstrapFormMixin, forms.Form):
    q = forms.CharField(max_length=120, required=False, label="Search")
    kind = forms.ChoiceField(
        required=False,
        choices=[("", "All types"), *Transaction.Kind.choices],
        label="Type",
    )
    expense_category = forms.ModelChoiceField(
        queryset=ExpenseCategory.objects.none(),
        required=False,
        label="Expense category",
        empty_label="All categories",
    )
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(),
        required=False,
        label="Branch",
        empty_label="All branches",
    )
    currency_code = forms.ChoiceField(required=False, label="Currency")
    date_from = forms.DateField(
        required=False,
        label="From",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        label="To",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["expense_category"].queryset = ExpenseCategory.objects.filter(
            organization=organization,
        )
        self.fields["branch"].queryset = Branch.objects.filter(organization=organization)
        currencies = Transaction.objects.filter(organization=organization).values_list(
            "currency_code", flat=True
        ).distinct().order_by("currency_code")
        self.fields["currency_code"].choices = [
            ("", "All currencies"),
            *((currency, currency) for currency in currencies),
        ]
        self._style_fields()

    def clean(self):
        cleaned_data = super().clean()
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_from > date_to:
            self.add_error("date_to", "The end date must be on or after the start date.")
        return cleaned_data
