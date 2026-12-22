from django import forms

from apps.accounts.forms import BootstrapFormMixin
from apps.impact.projects.models import Project

from .models import ProgramLocation


class ProgramLocationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProgramLocation
        fields = ["project", "name", "location_type", "latitude", "longitude", "description", "is_active"]
        widgets = {
            "latitude": forms.NumberInput(attrs={"step": "0.000001", "min": "-90", "max": "90"}),
            "longitude": forms.NumberInput(attrs={"step": "0.000001", "min": "-180", "max": "180"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.filter(organization=organization).order_by("name")
        self.fields["project"].required = False
        self.fields["latitude"].help_text = "Decimal degrees from -90 (south) to 90 (north)."
        self.fields["longitude"].help_text = "Decimal degrees from -180 (west) to 180 (east)."
        self._style_fields()
