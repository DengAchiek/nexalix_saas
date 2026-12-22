from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.permissions.models import Role


class InvitationForm(BootstrapFormMixin, forms.Form):
    email = forms.EmailField(label="Team member email address")

    role = forms.ModelChoiceField(queryset=Role.objects.none(), label="Organization role")

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields["email"].widget.attrs["placeholder"] = "name@example.com"
        self.organization = organization
        if organization:
            self.fields["role"].queryset = organization.roles.exclude(key=Role.Key.OWNER)
            self.fields["role"].initial = self.fields["role"].queryset.filter(
                key=Role.Key.STAFF
            ).first()
        self._style_fields()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class RoleAssignmentForm(BootstrapFormMixin, forms.Form):
    role = forms.ModelChoiceField(queryset=Role.objects.none(), label="Organization role")

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        if organization:
            self.fields["role"].queryset = organization.roles.exclude(key=Role.Key.OWNER)
        self._style_fields()
