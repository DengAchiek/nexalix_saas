"""Validated organization create and settings forms."""
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.forms import BootstrapFormMixin

from .models import Branch, BusinessProfile, Organization


class OrganizationForm(BootstrapFormMixin, forms.ModelForm):
    MAX_LOGO_BYTES = 5 * 1024 * 1024
    MAX_LOGO_DIMENSION = 4096
    ALLOWED_FORMATS = {
        "JPEG": {".jpg", ".jpeg"},
        "PNG": {".png"},
        "WEBP": {".webp"},
    }

    class Meta:
        model = Organization
        fields = [
            "name",
            "organization_type",
            "logo",
            "email",
            "phone_number",
            "physical_address",
            "country",
            "website",
            "registration_details",
        ]
        widgets = {
            "organization_type": forms.Select(),
            "logo": forms.ClearableFileInput(
                attrs={"accept": "image/jpeg,image/png,image/webp"}
            ),
            "phone_number": forms.TextInput(attrs={"autocomplete": "tel"}),
            "physical_address": forms.TextInput(attrs={"autocomplete": "street-address"}),
            "country": forms.TextInput(attrs={"autocomplete": "country-name"}),
            "website": forms.URLInput(attrs={"placeholder": "https://example.org"}),
            "registration_details": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, account_type=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and account_type in Organization.Type.values:
            self.fields["organization_type"].choices = [
                (account_type, Organization.Type(account_type).label)
            ]
            self.fields["organization_type"].initial = account_type
            self.fields["organization_type"].disabled = True
        self.fields["logo"].help_text = "JPEG, PNG or WebP, up to 5 MB and 4096 × 4096 pixels."
        self._style_fields()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_organization_type(self):
        organization_type = self.cleaned_data["organization_type"]
        if (
            self.instance.pk
            and not self.instance._state.adding
            and organization_type != self.instance.organization_type
        ):
            raise ValidationError("Organization type is fixed when the organization is created.")
        return organization_type

    def clean_phone_number(self):
        return self.cleaned_data["phone_number"].strip()

    def clean_physical_address(self):
        return self.cleaned_data["physical_address"].strip()

    def clean_country(self):
        return self.cleaned_data["country"].strip()

    def clean_registration_details(self):
        return self.cleaned_data["registration_details"].strip()

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        if not logo:
            return logo
        if logo.size > self.MAX_LOGO_BYTES:
            raise ValidationError("The logo must be 5 MB or smaller.")

        image = getattr(logo, "image", None)
        image_format = getattr(image, "format", "")
        allowed_extensions = self.ALLOWED_FORMATS.get(image_format)
        if not allowed_extensions or Path(logo.name).suffix.lower() not in allowed_extensions:
            raise ValidationError("Upload a matching JPEG, PNG or WebP image.")
        if max(image.size) > self.MAX_LOGO_DIMENSION:
            raise ValidationError("The logo dimensions must be 4096 × 4096 pixels or smaller.")
        return logo


class BusinessProfileForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = BusinessProfile
        fields = [
            "trading_name",
            "industry",
            "tax_identifier",
            "currency_code",
            "fiscal_year_start_month",
        ]
        widgets = {
            "fiscal_year_start_month": forms.Select(choices=[("", "Select month")] + [
                (month, month_name)
                for month, month_name in enumerate(
                    ["January", "February", "March", "April", "May", "June",
                     "July", "August", "September", "October", "November", "December"],
                    start=1,
                )
            ]),
        }
        help_texts = {
            "currency_code": "Optional ISO 4217 code, such as KES or USD. No default is assumed.",
            "fiscal_year_start_month": "Optional; leave blank until the business confirms it.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trading_name"].required = False
        self.fields["industry"].required = False
        self.fields["tax_identifier"].required = False
        self.fields["currency_code"].required = False
        self.fields["currency_code"].widget.attrs["maxlength"] = 3
        self._style_fields()

    def clean_currency_code(self):
        return self.cleaned_data["currency_code"].strip().upper()


class BranchForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Branch
        fields = [
            "name",
            "code",
            "email",
            "phone_number",
            "address",
            "city",
            "country",
            "is_headquarters",
            "status",
        ]
        widgets = {
            "address": forms.TextInput(attrs={"autocomplete": "street-address"}),
            "city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
            "country": forms.TextInput(attrs={"autocomplete": "country-name"}),
            "phone_number": forms.TextInput(attrs={"autocomplete": "tel"}),
        }

    def __init__(self, *args, organization, business_profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.business_profile = business_profile
        self._style_fields()

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean(self):
        cleaned_data = super().clean()
        code = cleaned_data.get("code")
        is_headquarters = cleaned_data.get("is_headquarters")
        existing = Branch.objects.filter(organization=self.organization)
        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.pk)
        if code and existing.filter(code__iexact=code).exists():
            self.add_error("code", "This branch code is already in use by this organization.")
        if is_headquarters and existing.filter(is_headquarters=True).exists():
            self.add_error("is_headquarters", "This organization already has a headquarters branch.")
        return cleaned_data

    def save(self, commit=True):
        branch = super().save(commit=False)
        branch.organization = self.organization
        branch.business_profile = self.business_profile
        if commit:
            branch.save()
            self.save_m2m()
        return branch
