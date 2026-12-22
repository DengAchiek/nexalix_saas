"""Validated public contact form."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin

from .models import ContactInquiry


class ContactInquiryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ContactInquiry
        fields = ["name", "email", "workspace_type", "organization_name", "message"]
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "workspace_type": forms.Select(),
            "organization_name": forms.TextInput(attrs={"autocomplete": "organization"}),
            "message": forms.Textarea(attrs={"rows": 5, "maxlength": 4000}),
        }
        labels = {"workspace_type": "Workspace you’re interested in"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["workspace_type"].required = False
        self.fields["workspace_type"].choices = [
            ("", "Select a workspace (optional)"),
            *ContactInquiry.WorkspaceType.choices,
        ]
        self.fields["organization_name"].required = False
        self.fields["organization_name"].help_text = "Optional for organization enquiries."
        self._style_fields()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_organization_name(self):
        return self.cleaned_data["organization_name"].strip()

    def clean_message(self):
        return self.cleaned_data["message"].strip()
