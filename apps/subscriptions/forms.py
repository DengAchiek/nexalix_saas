"""Forms for selecting a monthly paid plan."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin

from .models import Subscription, SubscriptionPlan


class PlanSelectionForm(BootstrapFormMixin, forms.Form):
    plan = forms.ModelChoiceField(queryset=SubscriptionPlan.objects.none(), label="Plan")
    billing_cycle = forms.ChoiceField(
        choices=[(Subscription.BillingCycle.MONTHLY, "Monthly")],
        label="Billing option",
        initial=Subscription.BillingCycle.MONTHLY,
    )

    def __init__(self, *args, include_trial=False, is_personal=False, **kwargs):
        super().__init__(*args, **kwargs)
        plans = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        if is_personal:
            plans = plans.exclude(slug="enterprise")
        self.fields["plan"].queryset = plans
        self._style_fields()

    def clean(self):
        cleaned_data = super().clean()
        plan = cleaned_data.get("plan")
        cycle = cleaned_data.get("billing_cycle")
        if plan and (plan.slug == "free-trial" or cycle != Subscription.BillingCycle.MONTHLY):
            self.add_error("billing_cycle", "Choose an available monthly paid plan.")
        return cleaned_data
