from datetime import timedelta

from django import forms

from apps.accounts.forms import BootstrapFormMixin


class AnalyticsDateRangeForm(BootstrapFormMixin, forms.Form):
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start_date"].label = "From"
        self.fields["end_date"].label = "To"
        self._style_fields()

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end:
            if end < start:
                self.add_error("end_date", "The end date must be on or after the start date.")
            elif end - start > timedelta(days=366):
                self.add_error("end_date", "Choose a date range of no more than one year.")
        return cleaned
