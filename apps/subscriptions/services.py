"""Subscription lifecycle operations and plan entitlement checks."""
from datetime import datetime, timedelta, timezone as datetime_timezone
import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from decimal import Decimal

try:
    import stripe
except ModuleNotFoundError:  # Keep local Django commands usable until requirements are installed.
    stripe = None

from django.conf import settings
from django.core.cache import cache

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.services import record_audit_event

from .models import MobileMoneyPayment, Subscription, SubscriptionHistory, SubscriptionPlan

CURRENT_STATUSES = (
    Subscription.Status.PENDING,
    Subscription.Status.TRIALING,
    Subscription.Status.ACTIVE,
    Subscription.Status.PAST_DUE,
)
ENTITLED_STATUSES = (Subscription.Status.TRIALING, Subscription.Status.ACTIVE)
TRIAL_DAYS = 10


class StripeConfigurationError(Exception):
    """The Stripe integration is not configured for this deployment."""


class PayPalConfigurationError(Exception):
    """PayPal credentials or subscription plan identifiers are incomplete."""


def _stripe_client():
    if stripe is None:
        raise StripeConfigurationError("Install the project requirements before enabling Stripe billing.")
    if not settings.STRIPE_SECRET_KEY:
        raise StripeConfigurationError("Stripe checkout is not configured yet. Please contact Nexalix support.")
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY)


def _paypal_base_url():
    if settings.PAYPAL_ENVIRONMENT == "sandbox":
        return "https://api-m.sandbox.paypal.com"
    if settings.PAYPAL_ENVIRONMENT == "live":
        return "https://api-m.paypal.com"
    raise PayPalConfigurationError("PAYPAL_ENVIRONMENT must be sandbox or live.")


def _paypal_http(method, url, *, body=None, headers=None):
    request = Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read()
    except (HTTPError, URLError, TimeoutError) as error:
        raise PayPalConfigurationError("PayPal could not complete the request. Try again shortly.") from error
    try:
        return json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, ValueError) as error:
        raise PayPalConfigurationError("PayPal returned an unexpected response.") from error


def _paypal_access_token():
    if not settings.PAYPAL_CLIENT_ID or not settings.PAYPAL_CLIENT_SECRET:
        raise PayPalConfigurationError("PayPal is not configured for this deployment.")
    cache_key = "nexalix:paypal:access-token:" + settings.PAYPAL_CLIENT_ID[:80]
    token = cache.get(cache_key)
    if token:
        return token
    credentials = base64.b64encode(
        f"{settings.PAYPAL_CLIENT_ID}:{settings.PAYPAL_CLIENT_SECRET}".encode()
    ).decode("ascii")
    result = _paypal_http(
        "POST",
        _paypal_base_url() + "/v1/oauth2/token",
        body=urlencode({"grant_type": "client_credentials"}).encode(),
        headers={"Authorization": f"Basic {credentials}", "Content-Type": "application/x-www-form-urlencoded"},
    )
    token = result.get("access_token")
    if not token:
        raise PayPalConfigurationError("PayPal did not return an access token.")
    cache.set(cache_key, token, timeout=max(60, int(result.get("expires_in", 300)) - 60))
    return token


def _paypal_api(method, path, *, payload=None, request_id=None):
    headers = {"Authorization": f"Bearer {_paypal_access_token()}", "Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    if request_id:
        headers["PayPal-Request-Id"] = request_id
    return _paypal_http(method, _paypal_base_url() + path, body=body, headers=headers)


def begin_paypal_subscription_checkout(request, plan, *, actor, organization=None, user=None, return_url=None):
    """Create a monthly PayPal subscription after trial or for a direct purchase."""
    if not plan.is_active or plan.slug == "free-trial":
        raise ValidationError("Choose an active paid subscription plan.")
    if plan.currency_code != "USD" or not settings.PAYPAL_PLAN_IDS.get(plan.slug):
        raise PayPalConfigurationError("A PayPal USD plan has not been configured for this tier.")
    owner, _ = _owner_filter(organization=organization, user=user)
    if user is not None and plan.slug == "enterprise":
        raise ValidationError("Enterprise is available to organization workspaces only.")
    subscription = Subscription.objects.filter(**owner, status__in=CURRENT_STATUSES).select_related("plan").first()
    if subscription and subscription.status == Subscription.Status.PENDING \
            and subscription.payment_provider == "paypal" and subscription.paypal_approval_url:
        if subscription.plan_id == plan.pk:
            return subscription.paypal_approval_url
        raise ValidationError("A PayPal checkout is already pending for another plan. Finish or cancel it before changing plans.")
    expired_trial = bool(
        subscription
        and subscription.status == Subscription.Status.TRIALING
        and subscription.trial_expires_at
        and subscription.trial_expires_at <= timezone.now()
    )
    if subscription and subscription.status != Subscription.Status.PENDING and not expired_trial:
        raise ValidationError("This workspace already has a subscription. Manage it from the billing page.")
    if subscription and subscription.payment_provider == "stripe":
        raise ValidationError("A card checkout is already pending. Finish or cancel it before switching providers.")
    if subscription and subscription.payment_provider in ("mpesa", "airtel", "mtn") and subscription.mobile_money_payments.filter(
        status__in=(MobileMoneyPayment.Status.INITIATING, MobileMoneyPayment.Status.PENDING,
                    MobileMoneyPayment.Status.INITIATION_UNKNOWN)
    ).exists():
        raise ValidationError("A mobile-money request is already awaiting a result. Check its status before switching providers.")

    is_new = subscription is None
    if is_new:
        subscription = Subscription.objects.create(
            **owner, plan=plan, status=Subscription.Status.PENDING,
            billing_cycle=Subscription.BillingCycle.MONTHLY,
            started_at=timezone.now(), created_by=actor,
        )
        _record_history(
            subscription, SubscriptionHistory.EventType.CREATED, actor=actor,
            new_plan=plan, new_status=Subscription.Status.PENDING,
            new_billing_cycle=Subscription.BillingCycle.MONTHLY,
        )

    return_url = return_url or "/"
    success_url = request.build_absolute_uri(return_url)
    success_url += ("&" if "?" in success_url else "?") + urlencode({"checkout": "success", "provider": "paypal"})
    cancel_url = request.build_absolute_uri(return_url)
    cancel_url += ("&" if "?" in cancel_url else "?") + urlencode({"checkout": "cancelled", "provider": "paypal"})
    try:
        result = _paypal_api("POST", "/v1/billing/subscriptions", payload={
            "plan_id": settings.PAYPAL_PLAN_IDS[plan.slug],
            "custom_id": str(subscription.pk),
            "subscriber": {"email_address": actor.email},
            "application_context": {
                "brand_name": "Nexalix",
                "user_action": "SUBSCRIBE_NOW",
                "shipping_preference": "NO_SHIPPING",
                "return_url": success_url,
                "cancel_url": cancel_url,
            },
        }, request_id=f"nexalix-{subscription.pk}-{plan.slug}")
    except PayPalConfigurationError:
        if is_new:
            subscription.delete()
        raise
    approval_url = next((link.get("href") for link in result.get("links", [])
                         if link.get("rel") == "approve"), None)
    remote_id = result.get("id")
    if not remote_id or not approval_url:
        if is_new:
            subscription.delete()
        raise PayPalConfigurationError("PayPal did not return a subscription approval link.")

    subscription.plan = plan
    subscription.status = Subscription.Status.PENDING
    subscription.billing_cycle = Subscription.BillingCycle.MONTHLY
    subscription.payment_provider = "paypal"
    subscription.paypal_subscription_id = remote_id
    subscription.paypal_approval_url = approval_url
    subscription.save(update_fields=[
        "plan", "status", "billing_cycle", "payment_provider",
        "paypal_subscription_id", "paypal_approval_url", "updated_at",
    ])
    if organization is not None:
        record_audit_event(
            organization=organization, actor=actor, action="subscription.paypal_checkout_started",
            resource_type="subscription", resource_id=subscription.pk,
            summary="PayPal subscription checkout started", metadata={"plan": plan.slug},
        )
    return approval_url


def _owner_filter(*, organization=None, user=None):
    if bool(organization) == bool(user):
        raise ValidationError("A subscription must belong to one organization or one personal account.")
    if organization is not None:
        if organization.status != "active":
            raise ValidationError("Subscriptions can only be assigned to active organizations.")
        return {"organization": organization}, organization.created_by
    if getattr(user, "account_type", None) != "personal":
        raise ValidationError("Only personal accounts can hold an individual subscription.")
    return {"user": user}, user


def begin_paid_subscription_checkout(request, plan, *, actor, organization=None, user=None, return_url=None):
    """Create a card checkout. Trials are started separately without payment data."""
    if not plan.is_active or plan.slug == "free-trial":
        raise ValidationError("Choose an active paid subscription plan.")
    if plan.monthly_price is None or not plan.currency_code:
        raise ValidationError("This plan is not ready for online billing.")
    if user is not None and plan.slug == "enterprise":
        raise ValidationError("Enterprise is available to organization workspaces only.")

    owner, _billing_owner = _owner_filter(organization=organization, user=user)
    client = _stripe_client()
    subscription = Subscription.objects.filter(
        **owner, status__in=CURRENT_STATUSES
    ).select_related("plan").first()
    is_new = subscription is None

    expired_trial = bool(
        subscription
        and subscription.status == Subscription.Status.TRIALING
        and subscription.trial_expires_at
        and subscription.trial_expires_at <= timezone.now()
    )
    if subscription and subscription.status != Subscription.Status.PENDING and not expired_trial:
        raise ValidationError("This workspace already has a subscription. Manage it from the billing portal.")
    if subscription and subscription.payment_provider == "paypal":
        raise ValidationError("A PayPal checkout is already pending. Finish it before switching providers.")
    if subscription and subscription.payment_provider in ("mpesa", "airtel", "mtn") and subscription.mobile_money_payments.filter(
        status__in=(MobileMoneyPayment.Status.INITIATING, MobileMoneyPayment.Status.PENDING,
                    MobileMoneyPayment.Status.INITIATION_UNKNOWN)
    ).exists():
        raise ValidationError("A mobile-money request is already awaiting a result. Check its status before switching providers.")
    if subscription and subscription.stripe_subscription_id:
        raise ValidationError("Stripe is still confirming this subscription. Refresh this page shortly.")
    if subscription and subscription.stripe_checkout_session_id:
        try:
            old_session = client.v1.checkout.sessions.retrieve(subscription.stripe_checkout_session_id)
        except stripe.StripeError as error:
            raise ValidationError("The existing checkout could not be resumed. Please try again shortly.") from error
        if getattr(old_session, "status", None) == "open" and subscription.plan_id == plan.pk:
            return old_session.url
        if getattr(old_session, "status", None) == "complete":
            raise ValidationError("Stripe is still confirming this subscription. Refresh this page shortly.")
        if getattr(old_session, "status", None) == "open":
            try:
                client.v1.checkout.sessions.expire(subscription.stripe_checkout_session_id)
            except stripe.StripeError as error:
                raise ValidationError("Close the current checkout before choosing another plan.") from error
        subscription.status = Subscription.Status.EXPIRED
        subscription.ended_at = timezone.now()
        subscription.save(update_fields=["status", "ended_at", "updated_at"])
        subscription = None
        is_new = True

    if subscription is not None and subscription.plan_id != plan.pk:
        subscription.plan = plan
        subscription.save(update_fields=["plan", "updated_at"])

    if subscription is None:
        subscription = Subscription.objects.create(
            **owner,
            plan=plan,
            status=Subscription.Status.PENDING,
            billing_cycle=Subscription.BillingCycle.MONTHLY,
            started_at=timezone.now(),
            created_by=actor,
        )
        _record_history(
            subscription,
            SubscriptionHistory.EventType.CREATED,
            actor=actor,
            new_plan=plan,
            new_status=Subscription.Status.PENDING,
            new_billing_cycle=Subscription.BillingCycle.MONTHLY,
        )

    return_url = return_url or "/"
    success_url = request.build_absolute_uri(return_url)
    success_url += ("&" if "?" in success_url else "?") + urlencode({"checkout": "success"})
    success_url += "&session_id={CHECKOUT_SESSION_ID}"
    cancel_url = request.build_absolute_uri(return_url)
    cancel_url += ("&" if "?" in cancel_url else "?") + urlencode({"checkout": "cancelled"})

    params = {
        "mode": "subscription",
        "payment_method_collection": "always",
        "customer_email": actor.email,
        "line_items": [{
            "price_data": {
                "currency": plan.currency_code.lower(),
                "product_data": {"name": f"Nexalix {plan.name}"},
                "unit_amount": int(Decimal(plan.monthly_price) * 100),
                "recurring": {"interval": "month"},
            },
            "quantity": 1,
        }],
        "subscription_data": {
            "metadata": {"nexalix_subscription_id": str(subscription.pk)},
        },
        "metadata": {"nexalix_subscription_id": str(subscription.pk)},
        "success_url": success_url,
        "cancel_url": cancel_url,
    }
    try:
        session = client.v1.checkout.sessions.create(params)
    except stripe.StripeError as error:
        if is_new:
            subscription.delete()
        raise ValidationError("Stripe could not start checkout. Please try again shortly.") from error
    if not session.url:
        if is_new:
            subscription.delete()
        raise ValidationError("Stripe did not return a checkout link. Please try again.")

    subscription.status = Subscription.Status.PENDING
    subscription.billing_cycle = Subscription.BillingCycle.MONTHLY
    subscription.payment_provider = "stripe"
    subscription.stripe_checkout_session_id = session.id
    subscription.stripe_checkout_url = session.url
    subscription.save(update_fields=[
        "status", "billing_cycle", "payment_provider",
        "stripe_checkout_session_id", "stripe_checkout_url", "updated_at",
    ])
    if organization is not None and is_new:
        record_audit_event(
            organization=organization,
            actor=actor,
            action="subscription.checkout_started",
            resource_type="subscription",
            resource_id=subscription.pk,
            summary="Subscription checkout started",
            metadata={"plan": plan.slug, "payment_method": "card"},
        )
    return session.url


def synchronize_stripe_subscription(remote_subscription, event_created=None):
    """Apply a verified Stripe subscription event to its matching local record."""
    metadata = getattr(remote_subscription, "metadata", None)
    local_id = metadata.get("nexalix_subscription_id") if metadata and hasattr(metadata, "get") else None
    stripe_id = getattr(remote_subscription, "id", None)
    subscription = None
    if local_id:
        subscription = Subscription.objects.filter(pk=local_id).first()
    if subscription is None and stripe_id:
        subscription = Subscription.objects.filter(stripe_subscription_id=stripe_id).first()
    if subscription is None:
        return None

    event_at = datetime.fromtimestamp(event_created, tz=datetime_timezone.utc) if event_created else None
    if event_at and subscription.stripe_last_event_at and event_at < subscription.stripe_last_event_at:
        return subscription

    status_map = {
        "trialing": Subscription.Status.TRIALING,
        "active": Subscription.Status.ACTIVE,
        "past_due": Subscription.Status.PAST_DUE,
        "unpaid": Subscription.Status.PAST_DUE,
        "canceled": Subscription.Status.CANCELED,
        "incomplete": Subscription.Status.PENDING,
        "incomplete_expired": Subscription.Status.EXPIRED,
        "paused": Subscription.Status.PAST_DUE,
    }
    stripe_status = getattr(remote_subscription, "status", "incomplete")
    new_status = status_map.get(stripe_status, Subscription.Status.PENDING)

    def from_timestamp(value):
        return datetime.fromtimestamp(value, tz=datetime_timezone.utc) if value else None

    period_start = from_timestamp(getattr(remote_subscription, "current_period_start", None))
    period_end = from_timestamp(getattr(remote_subscription, "current_period_end", None))
    trial_start = from_timestamp(getattr(remote_subscription, "trial_start", None))
    trial_end = from_timestamp(getattr(remote_subscription, "trial_end", None))
    if period_start is None or period_end is None:
        items = getattr(getattr(remote_subscription, "items", None), "data", []) or []
        if items:
            period_start = period_start or from_timestamp(getattr(items[0], "current_period_start", None))
            period_end = period_end or from_timestamp(getattr(items[0], "current_period_end", None))

    previous_status = subscription.status
    subscription.status = new_status
    subscription.payment_provider = "stripe"
    subscription.stripe_subscription_id = stripe_id
    customer = getattr(remote_subscription, "customer", None)
    subscription.stripe_customer_id = getattr(customer, "id", customer) or subscription.stripe_customer_id
    subscription.current_period_starts_at = period_start
    subscription.current_period_ends_at = period_end
    if trial_start is not None:
        subscription.trial_started_at = trial_start
    if trial_end is not None:
        subscription.trial_expires_at = trial_end
    subscription.stripe_last_event_at = event_at or subscription.stripe_last_event_at
    if new_status in (Subscription.Status.CANCELED, Subscription.Status.EXPIRED):
        subscription.ended_at = timezone.now()
    subscription.save(update_fields=[
        "status", "payment_provider", "stripe_subscription_id", "stripe_customer_id",
        "current_period_starts_at", "current_period_ends_at",
        "trial_started_at", "trial_expires_at", "stripe_last_event_at",
        "ended_at", "updated_at",
    ])

    if previous_status != new_status:
        _record_history(
            subscription,
            SubscriptionHistory.EventType.STATUS_CHANGED,
            previous_status=previous_status,
            new_status=new_status,
            new_plan=subscription.plan,
            new_billing_cycle=subscription.billing_cycle,
            metadata={"stripe_status": stripe_status},
        )
    if subscription.organization_id:
        record_audit_event(
            organization=subscription.organization,
            actor=None,
            action="subscription.stripe_status_changed",
            resource_type="subscription",
            resource_id=subscription.pk,
            summary="Stripe subscription status updated",
            metadata={"status": new_status, "stripe_event_created": event_created},
        )
    return subscription


def create_billing_portal_url(subscription, return_url):
    if not subscription.stripe_customer_id:
        raise ValidationError("Stripe has not linked a billing customer to this subscription yet.")
    client = _stripe_client()
    try:
        portal = client.v1.billing_portal.sessions.create({
            "customer": subscription.stripe_customer_id,
            "return_url": return_url,
        })
    except stripe.StripeError as error:
        raise ValidationError("Stripe could not open billing management. Please try again.") from error
    return portal.url


def _record_history(subscription, event_type, actor=None, **values):
    return SubscriptionHistory.objects.create(
        subscription=subscription,
        event_type=event_type,
        actor=actor,
        **values,
    )


@transaction.atomic
def start_trial_subscription(plan, *, actor, organization=None, user=None):
    """Start one workspace trial without asking for payment information."""
    owner, _ = _owner_filter(organization=organization, user=user)
    if not plan.is_active or plan.slug == "free-trial":
        raise ValidationError("Choose an active paid plan for your free trial.")
    if plan.monthly_price is None or not plan.currency_code:
        raise ValidationError("That plan is not configured for paid billing yet.")
    if user is not None and plan.slug == "enterprise":
        raise ValidationError("Enterprise is available to organization workspaces only.")
    if Subscription.objects.filter(**owner, status__in=CURRENT_STATUSES).exists():
        raise ValidationError("This workspace already has a current subscription.")
    if Subscription.objects.filter(**owner).filter(
        Q(trial_started_at__isnull=False)
        | Q(stripe_subscription_id__isnull=False)
        | Q(paypal_subscription_id__isnull=False)
        | Q(mobile_money_payments__status=MobileMoneyPayment.Status.PAID)
    ).exists():
        raise ValidationError("This workspace has already used its free trial.")

    now = timezone.now()
    trial_days = settings.SUBSCRIPTION_TRIAL_DAYS
    subscription = Subscription.objects.create(
        **owner,
        plan=plan,
        status=Subscription.Status.TRIALING,
        billing_cycle=Subscription.BillingCycle.TRIAL,
        started_at=now,
        trial_started_at=now,
        trial_expires_at=now + timedelta(days=trial_days),
        created_by=actor,
    )
    _record_history(
        subscription,
        SubscriptionHistory.EventType.CREATED,
        actor=actor,
        new_plan=plan,
        new_status=Subscription.Status.TRIALING,
        new_billing_cycle=Subscription.BillingCycle.TRIAL,
        metadata={"payment_details_collected": False, "trial_days": trial_days},
    )
    if organization is not None:
        record_audit_event(
            organization=organization,
            actor=actor,
            action="subscription.trial_started",
            resource_type="subscription",
            resource_id=subscription.pk,
            summary="No-cost subscription trial started",
            metadata={"plan": plan.slug, "trial_days": trial_days},
        )
    return subscription


@transaction.atomic
def start_subscription(organization, plan, billing_cycle, actor=None):
    """Assign a trial or record a paid-plan selection awaiting payment setup."""
    if not plan.is_active:
        raise ValidationError("That subscription plan is not available.")
    if organization.status != "active":
        raise ValidationError("Subscriptions can only be assigned to active organizations.")
    if Subscription.objects.filter(organization=organization, status__in=CURRENT_STATUSES).exists():
        raise ValidationError("This organization already has a current subscription.")

    now = timezone.now()
    if plan.slug == "free-trial":
        if billing_cycle != Subscription.BillingCycle.TRIAL:
            raise ValidationError("Choose the free trial billing option for this plan.")
        if not plan.trial_duration_days:
            raise ValidationError("The free trial duration has not been configured yet.")
        status = Subscription.Status.TRIALING
        trial_end = now + timedelta(days=plan.trial_duration_days)
        trial_start = now
        cycle = Subscription.BillingCycle.TRIAL
    else:
        if billing_cycle not in (Subscription.BillingCycle.MONTHLY, Subscription.BillingCycle.ANNUAL):
            raise ValidationError("Choose a monthly or annual billing option.")
        # Payment collection is intentionally not simulated. Paid plans remain pending
        # until a future payment integration confirms activation.
        status = Subscription.Status.PENDING
        trial_end = None
        trial_start = None
        cycle = billing_cycle

    subscription = Subscription.objects.create(
        organization=organization,
        plan=plan,
        status=status,
        billing_cycle=cycle,
        started_at=now,
        trial_started_at=trial_start,
        trial_expires_at=trial_end,
        created_by=actor,
    )
    _record_history(
        subscription,
        SubscriptionHistory.EventType.CREATED,
        actor=actor,
        new_plan=plan,
        new_status=status,
        new_billing_cycle=cycle,
    )
    record_audit_event(
        organization=organization, actor=actor, action="subscription.started",
        resource_type="subscription", resource_id=subscription.pk,
        summary="Organization subscription started",
        metadata={"plan": plan.slug, "status": status, "billing_cycle": cycle},
    )
    return subscription


@transaction.atomic
def request_plan_change(subscription, new_plan, billing_cycle, actor=None):
    """Record a plan change for future billing; do not activate or charge it."""
    if not new_plan.is_active:
        raise ValidationError("That subscription plan is not available.")
    if new_plan.slug == "free-trial":
        raise ValidationError("A free trial cannot be requested as a plan change.")
    if billing_cycle not in (Subscription.BillingCycle.MONTHLY, Subscription.BillingCycle.ANNUAL):
        raise ValidationError("Choose a monthly or annual billing option.")

    if subscription.status == Subscription.Status.PENDING:
        previous_plan = subscription.plan
        previous_cycle = subscription.billing_cycle
        subscription.plan = new_plan
        subscription.billing_cycle = billing_cycle
        subscription.save(update_fields=["plan", "billing_cycle", "updated_at"])
        _record_history(
            subscription,
            SubscriptionHistory.EventType.PLAN_CHANGED,
            actor=actor,
            previous_plan=previous_plan,
            new_plan=new_plan,
            previous_status=subscription.status,
            new_status=subscription.status,
            previous_billing_cycle=previous_cycle,
            new_billing_cycle=billing_cycle,
            metadata={"pending_payment": True},
        )
        record_audit_event(
            organization=subscription.organization, actor=actor,
            action="subscription.plan_changed", resource_type="subscription",
            resource_id=subscription.pk, summary="Subscription plan changed",
            metadata={"plan": new_plan.slug, "billing_cycle": billing_cycle},
        )
        return subscription

    if subscription.status not in ENTITLED_STATUSES:
        raise ValidationError("A plan change requires a trialing or active subscription.")
    if subscription.plan_id == new_plan.pk and subscription.billing_cycle == billing_cycle:
        raise ValidationError("That plan and billing cycle are already selected.")

    old_pending_plan = subscription.pending_plan
    old_pending_cycle = subscription.pending_billing_cycle
    subscription.pending_plan = new_plan
    subscription.pending_billing_cycle = billing_cycle
    subscription.save(update_fields=["pending_plan", "pending_billing_cycle", "updated_at"])
    _record_history(
        subscription,
        SubscriptionHistory.EventType.PLAN_CHANGE_REQUESTED,
        actor=actor,
        previous_plan=old_pending_plan or subscription.plan,
        new_plan=new_plan,
        previous_status=subscription.status,
        new_status=subscription.status,
        previous_billing_cycle=old_pending_cycle or subscription.billing_cycle,
        new_billing_cycle=billing_cycle,
        metadata={"awaiting_payment_integration": True},
    )
    record_audit_event(
        organization=subscription.organization, actor=actor,
        action="subscription.plan_change_requested", resource_type="subscription",
        resource_id=subscription.pk, summary="Subscription plan change requested",
        metadata={"plan": new_plan.slug, "billing_cycle": billing_cycle},
    )
    return subscription


@transaction.atomic
def cancel_subscription(subscription, actor=None):
    if subscription.status in (Subscription.Status.CANCELED, Subscription.Status.EXPIRED):
        raise ValidationError("This subscription has already ended.")
    previous_status = subscription.status
    previous_plan = subscription.plan
    previous_cycle = subscription.billing_cycle
    subscription.status = Subscription.Status.CANCELED
    subscription.ended_at = timezone.now()
    subscription.pending_plan = None
    subscription.pending_billing_cycle = ""
    subscription.save(update_fields=[
        "status", "ended_at", "pending_plan", "pending_billing_cycle", "updated_at",
    ])
    _record_history(
        subscription,
        SubscriptionHistory.EventType.CANCELED,
        actor=actor,
        previous_plan=previous_plan,
        new_plan=previous_plan,
        previous_status=previous_status,
        new_status=subscription.status,
        previous_billing_cycle=previous_cycle,
        new_billing_cycle=previous_cycle,
    )
    record_audit_event(
        organization=subscription.organization, actor=actor,
        action="subscription.cancelled", resource_type="subscription",
        resource_id=subscription.pk, summary="Organization subscription cancelled",
    )
    return subscription


def usable_subscription_for(organization, at=None):
    """Return the plan that currently grants features, if there is one."""
    at = at or timezone.now()
    subscription = (
        Subscription.objects.filter(organization=organization, status__in=ENTITLED_STATUSES)
        .select_related("plan")
        .first()
    )
    if subscription is None:
        return None
    if subscription.status == Subscription.Status.TRIALING:
        if subscription.trial_expires_at is None or subscription.trial_expires_at <= at:
            return None
    elif subscription.current_period_ends_at and subscription.current_period_ends_at <= at:
        return None
    return subscription


def usable_personal_subscription_for(user, at=None):
    """Return the current personal plan if its trial or paid period is valid."""
    at = at or timezone.now()
    subscription = (
        Subscription.objects.filter(user=user, status__in=ENTITLED_STATUSES)
        .select_related("plan")
        .first()
    )
    if subscription is None:
        return None
    if subscription.status == Subscription.Status.TRIALING:
        if subscription.trial_expires_at is None or subscription.trial_expires_at <= at:
            return None
    elif subscription.current_period_ends_at and subscription.current_period_ends_at <= at:
        return None
    return subscription


def organization_has_feature(organization, feature_code, at=None):
    subscription = usable_subscription_for(organization, at=at)
    if subscription is None:
        return False
    features = subscription.plan.features
    if isinstance(features, dict):
        return features.get(feature_code) is True
    return isinstance(features, list) and feature_code in features


def organization_plan_limits(organization):
    subscription = usable_subscription_for(organization)
    if subscription is None:
        # No public plan terms are configured yet; do not invent a seat or storage cap.
        return {"user_limit": None, "storage_limit_mb": None}
    return {
        "user_limit": subscription.plan.user_limit,
        "storage_limit_mb": subscription.plan.storage_limit_mb,
    }


def organization_can_add_member(organization, active_member_count=None):
    """Check the configured seat cap; None means the plan has no configured cap."""
    limit = organization_plan_limits(organization)["user_limit"]
    if limit is None:
        return True
    if active_member_count is None:
        from apps.memberships.models import OrganizationMembership

        active_member_count = OrganizationMembership.objects.filter(
            organization=organization,
            status=OrganizationMembership.Status.ACTIVE,
        ).count()
    return active_member_count < limit


def organization_within_storage_limit(organization, used_mb):
    limit = organization_plan_limits(organization)["storage_limit_mb"]
    return limit is None or used_mb <= limit


def organization_feature_required(feature_code):
    """Decorator for a view that requires a feature enabled on the active plan."""
    from functools import wraps

    from django.contrib.auth.decorators import login_required
    from django.http import Http404

    from apps.core.tenant import get_active_organization

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            organization = get_active_organization(request)
            if organization is None:
                raise Http404
            if not organization_has_feature(organization, feature_code):
                raise PermissionDenied("This feature is not available on the organization's plan.")
            request.active_organization = organization
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator
