"""Tenant-scoped subscription screens and plan requests."""
import json
from datetime import timezone as datetime_timezone
from uuid import UUID

try:
    import stripe
except ModuleNotFoundError:  # Stripe is optional for non-billing Django commands.
    stripe = None

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.views.generic import FormView, TemplateView, View

from apps.accounts.models import PersonalWorkspace
from apps.core.tenant import OrganizationPermissionRequiredMixin, set_active_organization
from apps.organizations.access import organizations_for
from apps.permissions.services import user_has_organization_permission

from .forms import (
    MobileMoneyCheckoutForm,
    MobileMoneyConfirmForm,
    PaidCheckoutForm,
    PlanSelectionForm,
    TrialSelectionForm,
)
from .models import MobileMoneyPayment, Subscription, SubscriptionHistory, SubscriptionPlan
from .mobile_money import (
    ACTIVE_PAYMENT_STATUSES,
    MARKETS,
    MobileMoneyConfigurationError,
    MobileMoneyProviderError,
    check_mobile_money_payment,
    confirm_mobile_money_payment,
    make_mobile_money_quote,
)
from .services import (
    StripeConfigurationError,
    PayPalConfigurationError,
    _paypal_api,
    _record_history,
    begin_paypal_subscription_checkout,
    begin_paid_subscription_checkout,
    create_billing_portal_url,
    request_plan_change,
    synchronize_stripe_subscription,
    start_trial_subscription,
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
    trial_expired = bool(
        current and current.status == Subscription.Status.TRIALING
        and current.trial_expires_at and current.trial_expires_at <= timezone.now()
    )
    wallet_payment = (
        current.mobile_money_payments.filter(status__in=ACTIVE_PAYMENT_STATUSES).first()
        if current else None
    )
    paid_period_expired = bool(
        current and current.status == Subscription.Status.ACTIVE
        and current.current_period_ends_at and current.current_period_ends_at <= timezone.now()
    )
    billing_needs_payment = bool(
        current is None or trial_expired or paid_period_expired
        or current.status == Subscription.Status.PAST_DUE
        or (current.status == Subscription.Status.PENDING and current.payment_provider in ("mpesa", "airtel", "mtn") and wallet_payment is None)
    )
    context.update({
        "organization": organization,
        "subscription_title": organization.name,
        "subscription": current or subscriptions.first(),
        "has_current_subscription": current is not None,
        "can_start_trial": not subscriptions.filter(
            Q(trial_started_at__isnull=False)
            | Q(stripe_subscription_id__isnull=False)
            | Q(paypal_subscription_id__isnull=False)
            | Q(mobile_money_payments__status=MobileMoneyPayment.Status.PAID)
        ).exists(),
        "plans": SubscriptionPlan.objects.filter(is_active=True).exclude(slug="free-trial"),
        "history": SubscriptionHistory.objects.filter(
            subscription__organization=organization
        ).select_related("subscription", "previous_plan", "new_plan", "actor")[:25],
        "can_manage_subscription": user_has_organization_permission(
            view.request.user, organization, "platform.subscription.manage"
        ),
        "start_form": TrialSelectionForm(),
        "start_url": reverse("subscriptions:start", kwargs={"organization_id": organization.pk}),
        "portal_url": reverse("subscriptions:portal", kwargs={"organization_id": organization.pk}),
        "checkout_url": reverse("subscriptions:checkout", kwargs={"organization_id": organization.pk}),
        "payment_form": PaidCheckoutForm(current_plan=current.plan if current else None),
        "mobile_money_form": MobileMoneyCheckoutForm(current_plan=current.plan if current else None),
        "mobile_money_quote_url": reverse("subscriptions:mobile_money_quote", kwargs={"organization_id": organization.pk}),
        "mobile_money_payment": wallet_payment,
        "trial_expired": trial_expired,
        "billing_needs_payment": billing_needs_payment,
    })
    action = view.request.resolver_match.url_name
    if "form" in context and action == "start":
        context["start_form"] = context["form"]
    elif "form" in context and action == "change_request":
        context["change_form"] = context["form"]
    elif "form" in context and action == "checkout":
        context["payment_form"] = context["form"]
    elif "form" in context and action == "mobile_money_quote":
        context["mobile_money_form"] = context["form"]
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
        "can_start_trial": not subscriptions.filter(
            Q(trial_started_at__isnull=False)
            | Q(stripe_subscription_id__isnull=False)
            | Q(paypal_subscription_id__isnull=False)
            | Q(mobile_money_payments__status=MobileMoneyPayment.Status.PAID)
        ).exists(),
        "plans": SubscriptionPlan.objects.filter(is_active=True).exclude(
            slug__in=["free-trial", "enterprise"]
        ),
        "history": SubscriptionHistory.objects.filter(
            subscription__user=view.request.user
        ).select_related("subscription", "previous_plan", "new_plan", "actor")[:25],
        "can_manage_subscription": True,
        "start_form": TrialSelectionForm(is_personal=True),
        "start_url": reverse("subscriptions:start_personal"),
        "portal_url": reverse("subscriptions:portal_personal"),
        "checkout_url": reverse("subscriptions:checkout_personal"),
        "payment_form": PaidCheckoutForm(
            is_personal=True, current_plan=current.plan if current else None
        ),
        "mobile_money_form": MobileMoneyCheckoutForm(
            is_personal=True, current_plan=current.plan if current else None
        ),
        "mobile_money_quote_url": reverse("subscriptions:mobile_money_quote_personal"),
        "mobile_money_payment": (
            current.mobile_money_payments.filter(status__in=ACTIVE_PAYMENT_STATUSES).first()
            if current else None
        ),
        "trial_expired": bool(
            current and current.status == Subscription.Status.TRIALING
            and current.trial_expires_at and current.trial_expires_at <= timezone.now()
        ),
    })
    current = context["subscription"] if context["has_current_subscription"] else None
    expired_paid_period = bool(
        current and current.status == Subscription.Status.ACTIVE
        and current.current_period_ends_at and current.current_period_ends_at <= timezone.now()
    )
    context["billing_needs_payment"] = bool(
        not context["has_current_subscription"] or context["trial_expired"] or expired_paid_period
        or (current and current.status == Subscription.Status.PAST_DUE)
        or (current and current.status == Subscription.Status.PENDING and current.payment_provider in ("mpesa", "airtel", "mtn") and context["mobile_money_payment"] is None)
    )
    if "form" in context:
        if view.request.resolver_match.url_name == "checkout_personal":
            context["payment_form"] = context["form"]
        elif view.request.resolver_match.url_name == "mobile_money_quote_personal":
            context["mobile_money_form"] = context["form"]
        else:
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
    form_class = TrialSelectionForm

    def form_valid(self, form):
        try:
            start_trial_subscription(
                form.cleaned_data["plan"],
                actor=self.request.user,
                organization=self.active_organization,
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Your 10-day trial has started. No payment details were requested.")
        return redirect(self.get_success_url())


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


class PaidCheckoutView(SubscriptionFormView):
    """Start post-trial card or PayPal checkout for an authorized organization."""
    form_class = PaidCheckoutForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        current = self.active_organization.subscriptions.filter(status__in=[
            Subscription.Status.PENDING, Subscription.Status.TRIALING,
            Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE,
        ]).select_related("plan").first()
        kwargs["current_plan"] = current.plan if current else None
        return kwargs

    def form_valid(self, form):
        provider = form.cleaned_data["payment_method"]
        try:
            kwargs = {
                "actor": self.request.user,
                "organization": self.active_organization,
                "return_url": self.get_success_url(),
            }
            if provider == "paypal":
                checkout_url = begin_paypal_subscription_checkout(
                    self.request, form.cleaned_data["plan"], **kwargs
                )
            elif provider == "card":
                checkout_url = begin_paid_subscription_checkout(
                    self.request, form.cleaned_data["plan"], **kwargs
                )
            else:
                form.add_error(None, "Choose one of the available payment methods.")
                return self.form_invalid(form)
        except (ValidationError, StripeConfigurationError, PayPalConfigurationError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        return redirect(checkout_url)


class MobileMoneyQuoteView(SubscriptionFormView):
    """Create a short-lived, displayed local-currency quote without charging."""
    form_class = MobileMoneyCheckoutForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        current = self.active_organization.subscriptions.filter(status__in=CURRENT_STATUSES).select_related("plan").first()
        kwargs["current_plan"] = current.plan if current else None
        return kwargs

    def form_valid(self, form):
        try:
            payment = make_mobile_money_quote(
                plan=form.cleaned_data["plan"],
                country_code=form.cleaned_data["country_code"],
                provider=form.cleaned_data["provider"],
                phone_number=form.cleaned_data["phone_number"],
                actor=self.request.user,
                organization=self.active_organization,
            )
        except (ValidationError, MobileMoneyConfigurationError, MobileMoneyProviderError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        return redirect("subscriptions:mobile_money_confirm", organization_id=self.active_organization.pk, payment_id=payment.pk)


class PersonalMobileMoneyQuoteView(FormView):
    template_name = "subscriptions/current.html"
    form_class = MobileMoneyCheckoutForm

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["is_personal"] = True
        current = Subscription.objects.filter(user=self.request.user, status__in=CURRENT_STATUSES).select_related("plan").first()
        kwargs["current_plan"] = current.plan if current else None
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
            payment = make_mobile_money_quote(
                plan=form.cleaned_data["plan"],
                country_code=form.cleaned_data["country_code"],
                provider=form.cleaned_data["provider"],
                phone_number=form.cleaned_data["phone_number"],
                actor=self.request.user,
                user=self.request.user,
            )
        except (ValidationError, MobileMoneyConfigurationError, MobileMoneyProviderError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        return redirect("subscriptions:mobile_money_confirm_personal", payment_id=payment.pk)


class MobileMoneyConfirmView(OrganizationSubscriptionPermissionMixin, FormView):
    permission_required = "platform.subscription.manage"
    template_name = "subscriptions/mobile_money_confirm.html"
    form_class = MobileMoneyConfirmForm

    def _get_payment(self):
        self.payment = MobileMoneyPayment.objects.filter(
            pk=self.kwargs.get("payment_id"), organization=self.active_organization,
        ).select_related("plan").first()
        if self.payment is None:
            raise Http404
        return self.payment

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self._get_payment()
        context.update({"payment": self.payment, "organization": self.active_organization, "market": MARKETS[self.payment.country_code]})
        return context

    def form_valid(self, form):
        self._get_payment()
        try:
            confirm_mobile_money_payment(self.payment.pk, organization=self.active_organization)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        return redirect("subscriptions:mobile_money_result", organization_id=self.active_organization.pk, payment_id=self.payment.pk)


class PersonalMobileMoneyConfirmView(FormView):
    template_name = "subscriptions/mobile_money_confirm.html"
    form_class = MobileMoneyConfirmForm

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        self.payment = MobileMoneyPayment.objects.filter(
            pk=kwargs.get("payment_id"), user=request.user,
        ).select_related("plan").first()
        if self.payment is None:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"payment": self.payment, "organization": None, "market": MARKETS[self.payment.country_code]})
        return context

    def form_valid(self, form):
        try:
            confirm_mobile_money_payment(self.payment.pk, user=self.request.user)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        return redirect("subscriptions:mobile_money_result_personal", payment_id=self.payment.pk)


class MobileMoneyResultView(OrganizationSubscriptionPermissionMixin, TemplateView):
    permission_required = "platform.subscription.view"
    template_name = "subscriptions/mobile_money_result.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self.payment = MobileMoneyPayment.objects.filter(
            pk=self.kwargs.get("payment_id"), organization=self.active_organization,
        ).select_related("plan", "subscription").first()
        if self.payment is None:
            raise Http404
        context.update({"payment": self.payment, "organization": self.active_organization, "market": MARKETS[self.payment.country_code]})
        return context


class PersonalMobileMoneyResultView(TemplateView):
    template_name = "subscriptions/mobile_money_result.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        self.payment = MobileMoneyPayment.objects.filter(
            pk=kwargs.get("payment_id"), user=request.user,
        ).select_related("plan", "subscription").first()
        if self.payment is None:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"payment": self.payment, "organization": None, "market": MARKETS[self.payment.country_code]})
        return context


class MobileMoneyPaymentCheckView(View):
    """Ask the payment operator for a transaction status; never trust browser claims."""

    def post(self, request, payment_id, organization_id=None):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if organization_id:
            organization = organizations_for(request.user).filter(pk=organization_id, status="active").first()
            if organization is None or not user_has_organization_permission(
                request.user, organization, "platform.subscription.view"
            ):
                raise Http404
            payment = MobileMoneyPayment.objects.filter(pk=payment_id, organization=organization).first()
            result_url = "subscriptions:mobile_money_result"
            kwargs = {"organization_id": organization.pk, "payment_id": payment_id}
            check_mobile_money_payment(payment, actor=request.user) if payment else None
        else:
            if request.user.account_type != "personal":
                raise Http404
            payment = MobileMoneyPayment.objects.filter(pk=payment_id, user=request.user).first()
            result_url = "subscriptions:mobile_money_result_personal"
            kwargs = {"payment_id": payment_id}
            check_mobile_money_payment(payment, actor=request.user) if payment else None
        if payment is None:
            raise Http404
        return redirect(result_url, **kwargs)


@csrf_exempt
@require_POST
def mobile_money_provider_callback(request, provider):
    """Provider callbacks only trigger an authenticated server-side status query."""
    if provider not in ("mpesa", "mtn"):
        return HttpResponseBadRequest("Unsupported payment provider.")
    try:
        payment_id = UUID(request.GET.get("payment", ""))
    except (TypeError, ValueError):
        return HttpResponseBadRequest("Invalid payment reference.")
    payment = MobileMoneyPayment.objects.filter(pk=payment_id, provider=provider).first()
    if payment is None:
        return HttpResponse(status=200)
    if provider == "mpesa":
        try:
            callback = json.loads(request.body).get("Body", {}).get("stkCallback", {})
        except (UnicodeDecodeError, ValueError, AttributeError):
            return HttpResponseBadRequest("Invalid M-Pesa callback.")
        remote_reference = callback.get("CheckoutRequestID")
        if not remote_reference or not payment.provider_reference or remote_reference != payment.provider_reference:
            # Callback payloads are not trusted. Only poll the exact checkout
            # request ID returned to this payment by Daraja during initiation.
            return JsonResponse({"ResultCode": 0, "ResultDesc": "Callback received."})
    try:
        check_mobile_money_payment(payment, actor=None)
    except (MobileMoneyConfigurationError, MobileMoneyProviderError):
        pass
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Callback received."})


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
    form_class = TrialSelectionForm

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
            start_trial_subscription(
                form.cleaned_data["plan"],
                actor=self.request.user,
                user=self.request.user,
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Your 10-day trial has started. No payment details were requested.")
        return redirect("subscriptions:personal")


class PersonalPaidCheckoutView(FormView):
    template_name = "subscriptions/current.html"
    form_class = PaidCheckoutForm

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        if request.user.account_type != "personal":
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["is_personal"] = True
        current = Subscription.objects.filter(user=self.request.user, status__in=[
            Subscription.Status.PENDING, Subscription.Status.TRIALING,
            Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE,
        ]).select_related("plan").first()
        kwargs["current_plan"] = current.plan if current else None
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
        provider = form.cleaned_data["payment_method"]
        try:
            kwargs = {
                "actor": self.request.user,
                "user": self.request.user,
                "return_url": reverse("subscriptions:personal"),
            }
            if provider == "paypal":
                checkout_url = begin_paypal_subscription_checkout(
                    self.request, form.cleaned_data["plan"], **kwargs
                )
            elif provider == "card":
                checkout_url = begin_paid_subscription_checkout(
                    self.request, form.cleaned_data["plan"], **kwargs
                )
            else:
                form.add_error(None, "Choose one of the available payment methods.")
                return self.form_invalid(form)
        except (ValidationError, StripeConfigurationError, PayPalConfigurationError) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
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


@csrf_exempt
@require_POST
def paypal_webhook(request):
    if not settings.PAYPAL_WEBHOOK_ID:
        return JsonResponse({"error": "PayPal webhook is not configured."}, status=503)
    try:
        event = json.loads(request.body)
    except (UnicodeDecodeError, ValueError):
        return HttpResponseBadRequest("Invalid PayPal event.")
    if not isinstance(event, dict) or not isinstance(event.get("resource", {}), dict):
        return HttpResponseBadRequest("Invalid PayPal event.")

    try:
        verification = _paypal_api(
            "POST",
            "/v1/notifications/verify-webhook-signature",
            payload={
                "auth_algo": request.headers.get("PAYPAL-AUTH-ALGO", ""),
                "cert_url": request.headers.get("PAYPAL-CERT-URL", ""),
                "transmission_id": request.headers.get("PAYPAL-TRANSMISSION-ID", ""),
                "transmission_sig": request.headers.get("PAYPAL-TRANSMISSION-SIG", ""),
                "transmission_time": request.headers.get("PAYPAL-TRANSMISSION-TIME", ""),
                "webhook_id": settings.PAYPAL_WEBHOOK_ID,
                "webhook_event": event,
            },
        )
    except PayPalConfigurationError:
        return JsonResponse({"error": "PayPal event verification is unavailable."}, status=503)
    if verification.get("verification_status") != "SUCCESS":
        return HttpResponseBadRequest("Invalid PayPal signature.")

    event_type = event.get("event_type", "")
    resource = event.get("resource", {})
    remote_id = resource.get("billing_agreement_id") or resource.get("id")
    local_id = resource.get("custom_id")
    try:
        local_id = UUID(str(local_id)) if local_id else None
    except (TypeError, ValueError):
        local_id = None
    subscription = None
    if local_id:
        subscription = Subscription.objects.filter(pk=local_id, payment_provider="paypal").first()
    if subscription is None and remote_id:
        subscription = Subscription.objects.filter(
            paypal_subscription_id=remote_id, payment_provider="paypal"
        ).first()
    if subscription is None:
        return HttpResponse(status=200)
    if subscription.paypal_subscription_id and remote_id and subscription.paypal_subscription_id != remote_id:
        return HttpResponse(status=200)

    event_at = parse_datetime(event.get("create_time", ""))
    if event_at and timezone.is_naive(event_at):
        event_at = timezone.make_aware(event_at, timezone=datetime_timezone.utc)
    with transaction.atomic():
        subscription = Subscription.objects.select_for_update().get(pk=subscription.pk)
        if event_at and subscription.paypal_last_event_at and event_at < subscription.paypal_last_event_at:
            return HttpResponse(status=200)

        status_map = {
            "ACTIVE": Subscription.Status.ACTIVE,
            "APPROVAL_PENDING": Subscription.Status.PENDING,
            "APPROVED": Subscription.Status.PENDING,
            "SUSPENDED": Subscription.Status.PAST_DUE,
            "CANCELLED": Subscription.Status.CANCELED,
            "EXPIRED": Subscription.Status.EXPIRED,
        }
        if event_type == "BILLING.SUBSCRIPTION.PAYMENT.FAILED":
            new_status = Subscription.Status.PAST_DUE
        elif event_type in {
            "BILLING.SUBSCRIPTION.ACTIVATED", "BILLING.SUBSCRIPTION.RE-ACTIVATED",
            "BILLING.SUBSCRIPTION.UPDATED", "BILLING.SUBSCRIPTION.SUSPENDED",
            "BILLING.SUBSCRIPTION.CANCELLED", "BILLING.SUBSCRIPTION.EXPIRED",
        }:
            new_status = status_map.get(resource.get("status", ""))
            if event_type == "BILLING.SUBSCRIPTION.ACTIVATED":
                new_status = Subscription.Status.ACTIVE
            elif event_type == "BILLING.SUBSCRIPTION.RE-ACTIVATED":
                new_status = Subscription.Status.ACTIVE
            elif event_type == "BILLING.SUBSCRIPTION.SUSPENDED":
                new_status = Subscription.Status.PAST_DUE
            elif event_type == "BILLING.SUBSCRIPTION.CANCELLED":
                new_status = Subscription.Status.CANCELED
            elif event_type == "BILLING.SUBSCRIPTION.EXPIRED":
                new_status = Subscription.Status.EXPIRED
        else:
            return HttpResponse(status=200)

        previous_status = subscription.status
        if new_status:
            subscription.status = new_status
        if remote_id:
            subscription.paypal_subscription_id = remote_id
        subscription.payment_provider = "paypal"
        start_time = parse_datetime(resource.get("start_time", ""))
        next_billing = parse_datetime(
            (resource.get("billing_info") or {}).get("next_billing_time", "")
        )
        if start_time and timezone.is_naive(start_time):
            start_time = timezone.make_aware(start_time, timezone=datetime_timezone.utc)
        if next_billing and timezone.is_naive(next_billing):
            next_billing = timezone.make_aware(next_billing, timezone=datetime_timezone.utc)
        if start_time:
            subscription.current_period_starts_at = start_time
        if next_billing:
            subscription.current_period_ends_at = next_billing
        if event_at:
            subscription.paypal_last_event_at = event_at
        if subscription.status in (Subscription.Status.CANCELED, Subscription.Status.EXPIRED):
            subscription.ended_at = timezone.now()
        subscription.save(update_fields=[
            "status", "payment_provider", "paypal_subscription_id", "paypal_last_event_at",
            "current_period_starts_at", "current_period_ends_at", "ended_at", "updated_at",
        ])
        if previous_status != subscription.status:
            _record_history(
                subscription, SubscriptionHistory.EventType.STATUS_CHANGED,
                previous_status=previous_status, new_status=subscription.status,
                new_plan=subscription.plan, new_billing_cycle=subscription.billing_cycle,
                metadata={"paypal_event": event_type},
            )
            if subscription.organization_id:
                from apps.audit.services import record_audit_event
                record_audit_event(
                    organization=subscription.organization, actor=None,
                    action="subscription.paypal_status_changed", resource_type="subscription",
                    resource_id=subscription.pk, summary="PayPal subscription status updated",
                    metadata={"status": subscription.status, "paypal_event": event_type},
                )
    return HttpResponse(status=200)
