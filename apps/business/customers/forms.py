"""Validated customer create and update forms."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin

from .models import Customer


class CustomerForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Customer
        fields = [
            "name",
            "customer_type",
            "email",
            "phone_number",
            "category",
            "tax_identifier",
            "website",
            "billing_address",
            "city",
            "country",
            "notes",
            "status",
        ]
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone_number": forms.TextInput(attrs={"autocomplete": "tel"}),
            "website": forms.URLInput(attrs={"placeholder": "https://example.com"}),
            "billing_address": forms.TextInput(attrs={"autocomplete": "street-address"}),
            "city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
            "country": forms.TextInput(attrs={"autocomplete": "country-name"}),
            "notes": forms.Textarea(attrs={"rows": 4, "maxlength": 2000}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].help_text = "Use the customer's name or registered business name."
        self.fields["category"].help_text = "Optional label, for example Wholesale or Retail."
        self._style_fields()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_phone_number(self):
        return self.cleaned_data["phone_number"].strip()

    def clean_category(self):
        return self.cleaned_data["category"].strip()

    def clean_tax_identifier(self):
        return self.cleaned_data["tax_identifier"].strip()

    def clean_website(self):
        return self.cleaned_data["website"].strip()

    def clean_billing_address(self):
        return self.cleaned_data["billing_address"].strip()

    def clean_city(self):
        return self.cleaned_data["city"].strip()

    def clean_country(self):
        return self.cleaned_data["country"].strip()

    def clean_notes(self):
        return self.cleaned_data["notes"].strip()
