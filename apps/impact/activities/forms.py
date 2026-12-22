"""Validated activity forms with tenant-scoped project and assignee choices."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.memberships.models import OrganizationMembership
from apps.impact.projects.models import Project

from .models import Activity


class ActivityForm(BootstrapFormMixin, forms.ModelForm):
    progress_percent = forms.IntegerField(
        min_value=0,
        max_value=100,
        label="Progress (%)",
        widget=forms.NumberInput(attrs={"min": 0, "max": 100}),
    )

    class Meta:
        model = Activity
        fields = [
            "project", "title", "description", "status", "priority",
            "progress_percent", "assigned_to", "start_date", "due_date",
        ]
        labels = {"assigned_to": "Assigned to"}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        self.fields["project"].queryset = Project.objects.filter(
            organization=organization
        ).order_by("name")
        self.fields["assigned_to"].queryset = OrganizationMembership.objects.filter(
            organization=organization,
            status=OrganizationMembership.Status.ACTIVE,
        ).select_related("user").order_by("user__first_name", "user__last_name", "user__email")
        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].empty_label = "Unassigned"
        self._style_fields()

    def clean_title(self):
        return self.cleaned_data["title"].strip()

    def clean(self):
        cleaned = super().clean()
        project = cleaned.get("project")
        assignee = cleaned.get("assigned_to")
        if project and project.organization_id != self.organization.pk:
            self.add_error("project", "Select a project in this organization.")
        if assignee and (
            assignee.organization_id != self.organization.pk
            or assignee.status != OrganizationMembership.Status.ACTIVE
        ):
            self.add_error("assigned_to", "Select an active member of this organization.")
        return cleaned
