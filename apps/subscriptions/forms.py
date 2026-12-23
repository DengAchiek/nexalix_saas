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


class TrialSelectionForm(BootstrapFormMixin, forms.Form):
    """Choose the paid tier to use during a no-payment-details trial."""

    plan = forms.ModelChoiceField(queryset=SubscriptionPlan.objects.none(), label="Choose your plan")

    def __init__(self, *args, is_personal=False, **kwargs):
        super().__init__(*args, **kwargs)
        plans = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        if is_personal:
            plans = plans.exclude(slug="enterprise")
        self.fields["plan"].queryset = plans
        self._style_fields()


class PaidCheckoutForm(BootstrapFormMixin, forms.Form):
    plan = forms.ModelChoiceField(queryset=SubscriptionPlan.objects.none(), label="Plan")
    payment_method = forms.ChoiceField(
        choices=(("card", "Credit or debit card"), ("paypal", "PayPal")),
        label="Payment method",
    )

    def __init__(self, *args, is_personal=False, current_plan=None, **kwargs):
        super().__init__(*args, **kwargs)
        plans = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        if is_personal:
            plans = plans.exclude(slug="enterprise")
        self.fields["plan"].queryset = plans
        if current_plan is not None and not self.is_bound:
            self.initial["plan"] = current_plan.pk
        self._style_fields()


class MobileMoneyCheckoutForm(BootstrapFormMixin, forms.Form):
    """Choose a local wallet and review its converted monthly charge."""

    MARKET_CHOICES = (
        ("KE", "Kenya — KES"),
        ("UG", "Uganda — UGX"),
        ("RW", "Rwanda — RWF"),
        ("SS", "South Sudan — SSP"),
    )
    PROVIDERS_BY_COUNTRY = {
        "KE": (("mpesa", "M-Pesa"), ("airtel", "Airtel Money")),
        "UG": (("airtel", "Airtel Money"), ("mtn", "MTN MoMo")),
        "RW": (("airtel", "Airtel Money"), ("mtn", "MTN MoMo")),
        "SS": (("mtn", "MTN MoMo"),),
    }

    plan = forms.ModelChoiceField(queryset=SubscriptionPlan.objects.none(), label="Plan")
    country_code = forms.ChoiceField(choices=MARKET_CHOICES, label="Country")
    provider = forms.ChoiceField(
        choices=(
            ("", "Choose a provider"),
            ("mpesa", "M-Pesa"),
            ("airtel", "Airtel Money"),
            ("mtn", "MTN MoMo"),
        ),
        label="Mobile money provider",
    )
    phone_number = forms.CharField(
        label="Wallet phone number",
        max_length=24,
        help_text="Use the international format, for example +254712345678.",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "+254712345678"}),
    )

    def __init__(self, *args, is_personal=False, current_plan=None, **kwargs):
        super().__init__(*args, **kwargs)
        plans = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        if is_personal:
            plans = plans.exclude(slug="enterprise")
        self.fields["plan"].queryset = plans
        if current_plan is not None and not self.is_bound:
            self.initial["plan"] = current_plan.pk
        self._style_fields()

    def clean_phone_number(self):
        value = self.cleaned_data["phone_number"].strip()
        digits = "".join(character for character in value if character.isdigit())
        if not value.startswith("+") or not 8 <= len(digits) <= 15:
            raise forms.ValidationError("Enter the full mobile number with its country code, starting with +.")
        return "+" + digits

    def clean(self):
        cleaned_data = super().clean()
        country = cleaned_data.get("country_code")
        provider = cleaned_data.get("provider")
        if country and provider and provider not in dict(self.PROVIDERS_BY_COUNTRY.get(country, ())):
            self.add_error("provider", "Choose a provider available in the selected country.")
        return cleaned_data


class MobileMoneyConfirmForm(BootstrapFormMixin, forms.Form):
    confirm = forms.BooleanField(
        required=True,
        label="I approve sending this one-time payment request to my mobile wallet.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()
