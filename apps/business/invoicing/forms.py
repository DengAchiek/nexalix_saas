"""Validated invoice editor and payment forms."""
from django import forms
from django.core.validators import RegexValidator
from django.db.models import Q
from django.forms import formset_factory
from django.utils import timezone

from apps.accounts.forms import BootstrapFormMixin
from apps.organizations.models import Branch, BusinessProfile

from apps.business.customers.models import Customer
from .models import Invoice, Payment


class InvoiceForm(BootstrapFormMixin, forms.Form):
    customer = forms.ModelChoiceField(queryset=Customer.objects.none(), empty_label="Select a customer")
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(), required=False, empty_label="Organization-wide"
    )
    currency_code = forms.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Za-z]{3}$", "Enter a three-letter currency code, for example KES.")],
        help_text="Enter the invoice currency. Tax rules and a default currency are not assumed.",
    )
    due_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), label="Due date")
    notes = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, organization, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.invoice = invoice
        customers = Customer.objects.filter(organization=organization, status=Customer.Status.ACTIVE)
        if invoice:
            customers = Customer.objects.filter(organization=organization).filter(
                Q(status=Customer.Status.ACTIVE) | Q(pk=invoice.customer_id)
            )
        self.fields["customer"].queryset = customers.order_by("name")
        self.fields["branch"].queryset = Branch.objects.filter(
            organization=organization, status=Branch.Status.ACTIVE
        ).order_by("name")
        if invoice:
            self.initial.setdefault("customer", invoice.customer_id)
            self.initial.setdefault("branch", invoice.branch_id)
            self.initial.setdefault("currency_code", invoice.currency_code)
            self.initial.setdefault("due_date", invoice.due_date)
            self.initial.setdefault("notes", invoice.notes)
        else:
            try:
                profile = organization.business_profile
            except BusinessProfile.DoesNotExist:
                profile = None
            if profile and profile.currency_code:
                self.fields["currency_code"].initial = profile.currency_code
        self._style_fields()

    def clean_currency_code(self):
        return self.cleaned_data["currency_code"].strip().upper()

    def clean_notes(self):
        return self.cleaned_data["notes"].strip()


class InvoiceItemForm(BootstrapFormMixin, forms.Form):
    description = forms.CharField(max_length=255, label="Item or service")
    quantity = forms.DecimalField(
        max_digits=12, decimal_places=3, min_value=0.001, initial=1,
        widget=forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
    )
    unit_price = forms.DecimalField(
        max_digits=14, decimal_places=2, min_value=0,
        widget=forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
    )
    discount_rate = forms.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=100, initial=0,
        label="Discount (%)",
        widget=forms.NumberInput(attrs={"min": "0", "max": "100", "step": "0.01"}),
    )
    tax_rate = forms.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=100, required=False,
        label="Tax rate (%)",
        widget=forms.NumberInput(attrs={"min": "0", "max": "100", "step": "0.01"}),
        help_text="Leave blank if no rate has been determined for this item.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()

    def clean_description(self):
        return self.cleaned_data["description"].strip()


InvoiceItemFormSet = formset_factory(
    InvoiceItemForm, extra=1, can_delete=True, min_num=1, validate_min=True
)


class PaymentForm(BootstrapFormMixin, forms.Form):
    amount = forms.DecimalField(
        max_digits=14, decimal_places=2, min_value=0.01, label="Payment amount",
        widget=forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
    )
    payment_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), label="Payment date")
    method = forms.ChoiceField(choices=Payment.Method.choices, label="Payment method")
    reference = forms.CharField(max_length=80, required=False, label="Payment reference")
    notes = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_date"].initial = timezone.localdate()
        self._style_fields()

    def clean_reference(self):
        return self.cleaned_data["reference"].strip()

    def clean_notes(self):
        return self.cleaned_data["notes"].strip()
