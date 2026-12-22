"""Validated donor, grant, and project budget forms."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.impact.projects.models import Project

from .models import Donor, Grant, ProjectBudget


class DonorForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Donor
        fields = ["name", "donor_type", "contact_name", "email", "website", "notes", "is_active"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self._style_fields()

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        matches = Donor.objects.filter(organization=self.organization, name__iexact=name)
        if self.instance.pk:
            matches = matches.exclude(pk=self.instance.pk)
        if matches.exists():
            raise forms.ValidationError("A donor with this name already exists in this organization.")
        return name


class GrantForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Grant
        fields = [
            "donor", "title", "reference_code", "description", "status", "requested_amount",
            "awarded_amount", "currency", "application_due_date", "start_date", "end_date",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "application_due_date": forms.DateInput(attrs={"type": "date"}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["donor"].queryset = Donor.objects.filter(
            organization=organization, is_active=True
        ).order_by("name")
        self.fields["reference_code"].required = False
        self.fields["awarded_amount"].required = False
        for field_name in ("requested_amount", "awarded_amount"):
            self.fields[field_name].widget.attrs.update({"min": "0", "step": "0.01"})
        self.fields["currency"].help_text = "Three-letter currency code, for example USD or KES."
        self._style_fields()

    def clean_reference_code(self):
        code = self.cleaned_data["reference_code"].strip().upper()
        matches = Grant.objects.filter(organization=self.organization, reference_code__iexact=code)
        if code and self.instance.pk:
            matches = matches.exclude(pk=self.instance.pk)
        if code and matches.exists():
            raise forms.ValidationError("This grant reference is already used in this organization.")
        return code

    def clean_currency(self):
        return self.cleaned_data["currency"].strip().upper()


class ProjectBudgetForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectBudget
        fields = ["project", "category", "allocated_amount", "spent_amount", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organization, grant, **kwargs):
        super().__init__(*args, **kwargs)
        self.grant = grant
        self.fields["project"].queryset = Project.objects.filter(
            organization=organization
        ).order_by("name")
        self.fields["allocated_amount"].widget.attrs.update({"min": "0", "step": "0.01"})
        self.fields["spent_amount"].widget.attrs.update({"min": "0", "step": "0.01"})
        self.fields["spent_amount"].help_text = "Actual expenditure recorded against this allocation."
        self._style_fields()

    def clean(self):
        cleaned = super().clean()
        project = cleaned.get("project")
        category = cleaned.get("category", "").strip()
        if project and category:
            matches = ProjectBudget.objects.filter(
                grant=self.grant, project=project, category__iexact=category
            )
            if self.instance.pk:
                matches = matches.exclude(pk=self.instance.pk)
            if matches.exists():
                self.add_error("category", "This project already has this budget category for the selected grant.")
        return cleaned
