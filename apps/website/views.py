"""Public marketing pages. They hold no business data, so no models."""
from django.views.generic import TemplateView

from apps.subscriptions.models import SubscriptionPlan

class PublicPage(TemplateView):
    """Template view that marks the active navigation item."""

    nav = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = self.nav
        return context


class PricingView(PublicPage):
    template_name = "public/pricing.html"
    nav = "pricing"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plans"] = SubscriptionPlan.objects.filter(is_active=True)
        return context
