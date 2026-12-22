"""Tenant-scoped subscription screens and plan requests."""
try:
    import stripe
except ModuleNotFoundError:  # Stripe is optional for non-billing Django commands.
    stripe = None

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.views.generic import FormView, TemplateView, View

from apps.accounts.models import PersonalWorkspace
from apps.core.tenant import OrganizationPermissionRequiredMixin, set_active_organization
from apps.organizations.access import organizations_for
from apps.permissions.services import user_has_organization_permission

from .forms import PlanSelectionForm
from .models import Subscription, SubscriptionHistory, SubscriptionPlan
from .services import (
    StripeConfigurationError,
    begin_paid_subscription_checkout,
    create_billing_portal_url,
    request_plan_change,
    synchronize_stripe_subscription,
)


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
        "subscription_title": organization.name,
        "subscription": current or subscriptions.first(),
        "has_current_subscription": current is not None,
        "plans": SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial"),
        "history": SubscriptionHistory.objects.filter(
            subscription__organization=organization
        ).select_related("subscription", "previous_plan", "new_plan", "actor")[:25],
        "can_manage_subscription": user_has_organization_permission(
            view.request.user, organization, "platform.subscription.manage"
        ),
        "start_form": PlanSelectionForm(),
        "start_url": reverse("subscriptions:start", kwargs={"organization_id": organization.pk}),
        "portal_url": reverse("subscriptions:portal", kwargs={"organization_id": organization.pk}),
    })
    action = view.request.resolver_match.url_name
    if "form" in context and action == "start":
        context["start_form"] = context["form"]
    elif "form" in context and action == "change_request":
        context["change_form"] = context["form"]
    return context


def add_personal_subscription_context(view, context):
    subscriptions = Subscription.objects.filter(user=view.request.user).select_related("plan")
    current = subscriptions.filter(status__in=[
        Subscription.Status.PENDING,
        Subscription.Status.TRIALING,
        Subscription.Status.ACTIVE,
        Subscription.Status.PAST_DUE,
    ]).first()
    context.update({
        "organization": None,
        "subscription_title": view.workspace.name,
        "subscription": current or subscriptions.first(),
        "has_current_subscription": current is not None,
        "plans": SubscriptionPlan.objects.filter(is_active=True).exclude(
            slug__in=["free-trial", "enterprise"]
        ),
        "history": SubscriptionHistory.objects.filter(
            subscription__user=view.request.user
        ).select_related("subscription", "previous_plan", "new_plan", "actor")[:25],
        "can_manage_subscription": True,
        "start_form": PlanSelectionForm(is_personal=True),
        "start_url": reverse("subscriptions:start_personal"),
        "portal_url": reverse("subscriptions:portal_personal"),
    })
    if "form" in context:
        context["start_form"] = context["form"]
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
            checkout_url = begin_paid_subscription_checkout(
                self.request,
                form.cleaned_data["plan"],
                actor=self.request.user,
                organization=self.active_organization,
                return_url=self.get_success_url(),
            )
        except (ValidationError, StripeConfigurationError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.info(
            self.request,
            "Your 10-day trial begins after Stripe confirms checkout. Your selected monthly plan will renew automatically after the trial.",
        )
        return redirect(checkout_url)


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


class PersonalSubscriptionView(TemplateView):
    template_name = "subscriptions/current.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        self.workspace, _ = PersonalWorkspace.objects.get_or_create(
            user=request.user,
            defaults={"name": f"{request.user.display_name}'s Personal Workspace"},
        )
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return add_personal_subscription_context(self, context)


class PersonalSubscriptionStartView(FormView):
    template_name = "subscriptions/current.html"
    form_class = PlanSelectionForm

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["is_personal"] = True
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workspace, _ = PersonalWorkspace.objects.get_or_create(
            user=self.request.user,
            defaults={"name": f"{self.request.user.display_name}'s Personal Workspace"},
        )
        self.workspace = workspace
        return add_personal_subscription_context(self, context)

    def form_valid(self, form):
        try:
            checkout_url = begin_paid_subscription_checkout(
                self.request,
                form.cleaned_data["plan"],
                actor=self.request.user,
                user=self.request.user,
                return_url=reverse("subscriptions:personal"),
            )
        except (ValidationError, StripeConfigurationError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.info(
            self.request,
            "Your 10-day trial begins after Stripe confirms checkout. Your selected monthly plan will renew automatically after the trial.",
        )
        return redirect(checkout_url)


class OrganizationBillingPortalView(OrganizationSubscriptionPermissionMixin, View):
    permission_required = "platform.subscription.manage"

    def post(self, request, *args, **kwargs):
        subscription = self.active_organization.subscriptions.filter(
            status__in=[Subscription.Status.PENDING, Subscription.Status.TRIALING,
                        Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE]
        ).first()
        if subscription is None:
            raise Http404
        return_url = request.build_absolute_uri(
            reverse("subscriptions:current", kwargs={"organization_id": self.active_organization.pk})
        )
        try:
            return redirect(create_billing_portal_url(subscription, return_url))
        except ValidationError as error:
            messages.error(request, str(error))
            return redirect("subscriptions:current", organization_id=self.active_organization.pk)


class PersonalBillingPortalView(View):
    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        subscription = Subscription.objects.filter(
            user=request.user,
            status__in=[Subscription.Status.PENDING, Subscription.Status.TRIALING,
                        Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE],
        ).first()
        if subscription is None:
            raise Http404
        return_url = request.build_absolute_uri(reverse("subscriptions:personal"))
        try:
            return redirect(create_billing_portal_url(subscription, return_url))
        except ValidationError as error:
            messages.error(request, str(error))
            return redirect("subscriptions:personal")


@csrf_exempt
@require_POST
def stripe_webhook(request):
    if stripe is None or not settings.STRIPE_SECRET_KEY or not settings.STRIPE_WEBHOOK_SECRET:
        return JsonResponse({"error": "Stripe webhook is not configured."}, status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body,
            request.headers.get("Stripe-Signature", ""),
            settings.STRIPE_WEBHOOK_SECRET,
        )
    except ValueError:
        return HttpResponseBadRequest("Invalid payload.")
    except stripe.SignatureVerificationError:
        return HttpResponseBadRequest("Invalid Stripe signature.")

    event_type = event.type
    event_created = event.created
    remote = event.data.object
    if event_type in {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
    }:
        synchronize_stripe_subscription(remote, event_created=event_created)
    elif event_type == "checkout.session.completed":
        remote_id = getattr(remote, "subscription", None)
        remote_id = getattr(remote_id, "id", remote_id)
        if remote_id:
            try:
                subscription = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1.subscriptions.retrieve(remote_id)
            except stripe.StripeError:
                return HttpResponse(status=500)
            synchronize_stripe_subscription(subscription, event_created=event_created)
    elif event_type == "checkout.session.expired":
        metadata = getattr(remote, "metadata", None)
        local_id = metadata.get("nexalix_subscription_id") if metadata and hasattr(metadata, "get") else None
        subscription = Subscription.objects.filter(
            pk=local_id,
            status=Subscription.Status.PENDING,
            stripe_checkout_session_id=getattr(remote, "id", None),
        ).first()
        if subscription:
            previous_status = subscription.status
            subscription.status = Subscription.Status.EXPIRED
            subscription.ended_at = timezone.now()
            subscription.save(update_fields=["status", "ended_at", "updated_at"])
            SubscriptionHistory.objects.create(
                subscription=subscription,
                event_type=SubscriptionHistory.EventType.STATUS_CHANGED,
                previous_status=previous_status,
                new_status=subscription.status,
                new_plan=subscription.plan,
                new_billing_cycle=subscription.billing_cycle,
                metadata={"stripe_event": event_type},
            )
    return HttpResponse(status=200)
