"""Indicator setup and measurement submission forms."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.impact.projects.models import Objective

from .models import DataSubmission, Indicator, IndicatorPeriod


class IndicatorForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Indicator
        fields = [
            "objective", "name", "definition", "unit", "direction", "frequency",
            "baseline_value", "target_value", "is_active",
        ]
        widgets = {"definition": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["objective"].queryset = Objective.objects.filter(
            organization=organization
        ).select_related("project").order_by("project__name", "title")
        self.fields["objective"].label_from_instance = lambda item: f"{item.project.name} · {item.title}"
        self.fields["baseline_value"].widget.attrs.update({"step": "0.01", "min": "0"})
        self.fields["target_value"].widget.attrs.update({"step": "0.01", "min": "0"})
        self._style_fields()

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_unit(self):
        return self.cleaned_data["unit"].strip()


class IndicatorPeriodForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = IndicatorPeriod
        fields = ["period_start", "period_end", "target_value", "due_date"]
        widgets = {
            "period_start": forms.DateInput(attrs={"type": "date"}),
            "period_end": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target_value"].required = False
        self.fields["target_value"].widget.attrs.update({"step": "0.01", "min": "0"})
        self._style_fields()


class DataSubmissionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = DataSubmission
        fields = ["reported_value", "notes"]
        labels = {"reported_value": "Reported result"}
        widgets = {
            "reported_value": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "notes": forms.Textarea(attrs={"rows": 5, "maxlength": 4000}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class ReviewForm(BootstrapFormMixin, forms.Form):
    decision = forms.ChoiceField(choices=[("approve", "Approve result"), ("reject", "Request revision")])
    review_note = forms.CharField(max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()
