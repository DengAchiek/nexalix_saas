"""Tenant-scoped subscription screens and plan requests."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.urls import reverse
from django.views.generic import FormView, TemplateView

from apps.core.tenant import OrganizationPermissionRequiredMixin, set_active_organization
from apps.organizations.access import organizations_for
from apps.permissions.services import user_has_organization_permission

from .forms import PlanSelectionForm
from .models import Subscription, SubscriptionHistory, SubscriptionPlan
from .services import request_plan_change, start_subscription


class OrganizationSubscriptionPermissionMixin(OrganizationPermissionRequiredMixin):
    """Resolve URL organization IDs through the authenticated user's memberships."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"), status="active"
        ).first()
        if organization is None:
            raise Http404
        set_active_organization(request, organization)
        return super().dispatch(request, *args, **kwargs)


def add_subscription_context(view, context):
    organization = view.active_organization
    subscriptions = organization.subscriptions.select_related("plan", "pending_plan")
    current = subscriptions.filter(status__in=[
        Subscription.Status.PENDING,
        Subscription.Status.TRIALING,
        Subscription.Status.ACTIVE,
        Subscription.Status.PAST_DUE,
    ]).first()
    context.update({
        "organization": organization,
        "subscription": current or subscriptions.first(),
        "has_current_subscription": current is not None,
        "plans": SubscriptionPlan.objects.filter(is_active=True),
        "history": SubscriptionHistory.objects.filter(
            subscription__organization=organization
        ).select_related("subscription", "previous_plan", "new_plan", "actor")[:25],
        "can_manage_subscription": user_has_organization_permission(
            view.request.user, organization, "platform.subscription.manage"
        ),
        "start_form": PlanSelectionForm(),
        "change_form": PlanSelectionForm(include_trial=False),
    })
    action = view.request.resolver_match.url_name
    if "form" in context and action == "start":
        context["start_form"] = context["form"]
    elif "form" in context and action == "change_request":
        context["change_form"] = context["form"]
    return context


class CurrentSubscriptionView(OrganizationSubscriptionPermissionMixin, TemplateView):
    template_name = "subscriptions/current.html"
    permission_required = "platform.subscription.view"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return add_subscription_context(self, context)


class SubscriptionFormView(OrganizationSubscriptionPermissionMixin, FormView):
    template_name = "subscriptions/current.html"
    permission_required = "platform.subscription.manage"

    def get_context_data(self, **kwargs):
        return add_subscription_context(self, super().get_context_data(**kwargs))

    def get_success_url(self):
        return reverse("subscriptions:current", kwargs={"organization_id": self.active_organization.pk})

    def form_invalid(self, form):
        messages.error(self.request, "Review the subscription options and try again.")
        return super().form_invalid(form)


class StartSubscriptionView(SubscriptionFormView):
    form_class = PlanSelectionForm

    def form_valid(self, form):
        try:
            start_subscription(
                self.active_organization,
                form.cleaned_data["plan"],
                form.cleaned_data["billing_cycle"],
                actor=self.request.user,
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "The plan selection was recorded.")
        return super().form_valid(form)


class RequestPlanChangeView(SubscriptionFormView):
    form_class = PlanSelectionForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["include_trial"] = False
        return kwargs

    def form_valid(self, form):
        subscription = self.active_organization.subscriptions.filter(status__in=[
            Subscription.Status.PENDING,
            Subscription.Status.TRIALING,
            Subscription.Status.ACTIVE,
            Subscription.Status.PAST_DUE,
        ]).first()
        if subscription is None:
            form.add_error(None, "Assign a subscription before requesting a plan change.")
            return self.form_invalid(form)
        try:
            request_plan_change(
                subscription,
                form.cleaned_data["plan"],
                form.cleaned_data["billing_cycle"],
                actor=self.request.user,
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(
            self.request,
            "The plan change was recorded and is awaiting billing setup.",
        )
        return super().form_valid(form)
