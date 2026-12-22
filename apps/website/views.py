"""Public marketing pages and contact enquiries."""
from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import FormView, TemplateView

from apps.subscriptions.models import SubscriptionPlan

from .forms import ContactInquiryForm


class PublicPage(TemplateView):
    """Template view that marks the active navigation item."""

    nav = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = self.nav
        if self.template_name == "public/home.html":
            context["plans"] = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        return context


class PricingView(PublicPage):
    template_name = "public/pricing.html"
    nav = "pricing"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plans"] = SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial")
        return context


class ContactView(FormView):
    template_name = "public/contact.html"
    form_class = ContactInquiryForm
    nav = "contact"

    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get("topic") == "demo":
            initial["message"] = "I would like to request a Nexalix demonstration."
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_nav"] = self.nav
        context["contact_form"] = context["form"]
        return context

    def form_valid(self, form):
        inquiry = form.save()
        contact_email = settings.NEXALIX.get("CONTACT_EMAIL")
        if contact_email:
            send_mail(
                subject=f"Nexalix contact enquiry from {inquiry.name}",
                message=(
                    f"Name: {inquiry.name}\n"
                    f"Email: {inquiry.email}\n"
                    f"Workspace: {inquiry.get_workspace_type_display() or 'Not specified'}\n"
                    f"Organization: {inquiry.organization_name or 'Not specified'}\n\n"
                    f"{inquiry.message}"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL or None,
                recipient_list=[contact_email],
                fail_silently=True,
            )
        messages.success(self.request, "Thanks for contacting Nexalix. We’ll be in touch.")
        return redirect(f"{reverse('website:contact')}?sent=1")
