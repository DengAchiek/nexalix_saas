"""Privacy-conscious beneficiary, consent, and enrollment forms."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.impact.projects.models import Project

from .models import Beneficiary, ConsentRecord, ProjectEnrollment


class BeneficiaryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Beneficiary
        fields = [
            "reference_code", "display_name", "beneficiary_type", "age_group",
            "gender", "locality", "status",
        ]
        labels = {"display_name": "Beneficiary or group name", "gender": "Gender (optional)"}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["reference_code"].help_text = "Optional organization-local identifier."
        self.fields["gender"].required = False
        self.fields["locality"].required = False
        self._style_fields()

    def clean_reference_code(self):
        code = self.cleaned_data["reference_code"].strip().upper()
        if code:
            duplicates = Beneficiary.objects.filter(organization=self.organization, reference_code__iexact=code)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError("This beneficiary reference is already in use in this organization.")
        return code

    def clean_display_name(self):
        return self.cleaned_data["display_name"].strip()


class ProjectEnrollmentForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectEnrollment
        fields = ["project", "status", "enrolled_at", "notes"]
        widgets = {"enrolled_at": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, organization, beneficiary, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.beneficiary = beneficiary
        self.fields["project"].queryset = Project.objects.filter(
            organization=organization
        ).order_by("name")
        self.fields["notes"].required = False
        self._style_fields()

    def clean_project(self):
        project = self.cleaned_data["project"]
        duplicates = ProjectEnrollment.objects.filter(
            beneficiary=self.beneficiary, project=project
        )
        if self.instance.pk:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise forms.ValidationError("This beneficiary is already enrolled in the selected project.")
        return project


class ConsentRecordForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ConsentRecord
        fields = ["scope", "action", "method", "effective_at", "note"]
        widgets = {
            "effective_at": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 3, "maxlength": 300}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["note"].required = False
        self._style_fields()
