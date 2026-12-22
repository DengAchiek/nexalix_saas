"""Validated supplier forms."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin

from .models import Supplier


class SupplierForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            "name", "supplier_type", "email", "phone_number", "category", "tax_identifier",
            "website", "address", "city", "country", "payment_terms", "notes", "status",
        ]
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone_number": forms.TextInput(attrs={"autocomplete": "tel"}),
            "website": forms.URLInput(attrs={"placeholder": "https://example.com"}),
            "address": forms.TextInput(attrs={"autocomplete": "street-address"}),
            "city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
            "country": forms.TextInput(attrs={"autocomplete": "country-name"}),
            "notes": forms.Textarea(attrs={"rows": 4, "maxlength": 2000}),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["name"].help_text = "Use the supplier's registered or trading name."
        self._style_fields()

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        duplicates = Supplier.objects.filter(organization=self.organization, name__iexact=name)
        if self.instance.pk:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise forms.ValidationError("A supplier with this name already exists in this organization.")
        return name

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()
