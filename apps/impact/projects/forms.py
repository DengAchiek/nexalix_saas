"""Validated forms for NGO project delivery."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.memberships.models import OrganizationMembership

from .models import Objective, Project, ProjectMember


class ProjectForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Project
        fields = ["name", "code", "summary", "description", "status", "start_date", "end_date"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization or getattr(self.instance, "organization", None)
        self.fields["code"].required = False
        self.fields["code"].help_text = "Optional short reference, unique within this organization."
        self.fields["summary"].help_text = "A short description shown in the project list."
        self._style_fields()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if code and self.organization:
            duplicates = Project.objects.filter(organization=self.organization, code__iexact=code)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError("This project reference is already in use in this organization.")
        return code


class ProjectMemberForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectMember
        fields = ["membership", "role"]
        labels = {"membership": "Organization member", "role": "Project role"}

    def __init__(self, *args, organization, project, **kwargs):
        super().__init__(*args, **kwargs)
        existing_ids = project.members.values_list("membership_id", flat=True)
        self.fields["membership"].queryset = (
            OrganizationMembership.objects.filter(
                organization=organization,
                status=OrganizationMembership.Status.ACTIVE,
            )
            .exclude(pk__in=existing_ids)
            .select_related("user")
            .order_by("user__first_name", "user__last_name", "user__email")
        )
        self._style_fields()


class ObjectiveForm(BootstrapFormMixin, forms.ModelForm):
    progress_percent = forms.IntegerField(
        min_value=0,
        max_value=100,
        label="Progress (%)",
        widget=forms.NumberInput(attrs={"min": 0, "max": 100}),
    )

    class Meta:
        model = Objective
        fields = ["title", "description", "status", "progress_percent", "target_date"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "progress_percent": forms.NumberInput(attrs={"min": 0, "max": 100}),
            "target_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()

    def clean_title(self):
        return self.cleaned_data["title"].strip()
