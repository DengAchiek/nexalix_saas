"""Programme report generation form."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.impact.projects.models import Project


class ReportForm(BootstrapFormMixin, forms.Form):
    project = forms.ModelChoiceField(queryset=Project.objects.none())
    title = forms.CharField(max_length=180)
    period_start = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    period_end = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.filter(organization=organization).order_by("name")
        self._style_fields()

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("period_start")
        end = cleaned.get("period_end")
        if start and end and end < start:
            self.add_error("period_end", "The report end date must be on or after its start date.")
        return cleaned
