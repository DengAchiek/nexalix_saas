"""Forms for selecting plans in the active organization."""
from django import forms

from apps.accounts.forms import BootstrapFormMixin

from .models import Subscription, SubscriptionPlan


class PlanSelectionForm(BootstrapFormMixin, forms.Form):
    plan = forms.ModelChoiceField(queryset=SubscriptionPlan.objects.none(), label="Plan")
    billing_cycle = forms.ChoiceField(
        choices=[
            (Subscription.BillingCycle.TRIAL, "Free trial"),
            (Subscription.BillingCycle.MONTHLY, "Monthly"),
            (Subscription.BillingCycle.ANNUAL, "Annual"),
        ],
        label="Billing option",
    )

    def __init__(self, *args, include_trial=True, **kwargs):
        super().__init__(*args, **kwargs)
        plans = SubscriptionPlan.objects.filter(is_active=True)
        if not include_trial:
            plans = plans.exclude(slug="free-trial")
        self.fields["plan"].queryset = plans
        self.fields["billing_cycle"].choices = [
            (Subscription.BillingCycle.MONTHLY, "Monthly"),
            (Subscription.BillingCycle.ANNUAL, "Annual"),
        ]
        if include_trial:
            self.fields["billing_cycle"].choices.insert(0, (Subscription.BillingCycle.TRIAL, "Free trial"))
        self._style_fields()

    def clean(self):
        cleaned_data = super().clean()
        plan = cleaned_data.get("plan")
        cycle = cleaned_data.get("billing_cycle")
        if plan and cycle:
            if plan.slug == "free-trial" and cycle != Subscription.BillingCycle.TRIAL:
                self.add_error("billing_cycle", "Choose the free trial option for this plan.")
            elif plan.slug != "free-trial" and cycle == Subscription.BillingCycle.TRIAL:
                self.add_error("billing_cycle", "The free trial option is only available for the Free Trial plan.")
        return cleaned_data
