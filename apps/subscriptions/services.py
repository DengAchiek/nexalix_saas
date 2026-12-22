"""Subscription lifecycle operations and plan entitlement checks."""
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal
from urllib.parse import urlencode

try:
    import stripe
except ModuleNotFoundError:  # Keep local Django commands usable until requirements are installed.
    stripe = None

from django.conf import settings

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.services import record_audit_event

from .models import Subscription, SubscriptionHistory, SubscriptionPlan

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


def _stripe_client():
    if stripe is None:
        raise StripeConfigurationError("Install the project requirements before enabling Stripe billing.")
    if not settings.STRIPE_SECRET_KEY:
        raise StripeConfigurationError("Stripe checkout is not configured yet. Please contact Nexalix support.")
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY)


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
    """Create a Stripe Checkout session for a monthly plan and first-time trial."""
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

    if subscription and subscription.status != Subscription.Status.PENDING:
        raise ValidationError("This workspace already has a subscription. Manage it from the billing portal.")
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

    if subscription is not None and subscription.plan_id != plan.pk:
        subscription.plan = plan
        subscription.save(update_fields=["plan", "updated_at"])

    if subscription is None:
        had_previous_subscription = Subscription.objects.filter(**owner).filter(
            Q(trial_started_at__isnull=False) | Q(stripe_subscription_id__isnull=False)
        ).exists()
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
        trial_days = 0 if had_previous_subscription else settings.SUBSCRIPTION_TRIAL_DAYS
    else:
        had_previous_subscription = Subscription.objects.filter(**owner).exclude(pk=subscription.pk).filter(
            Q(trial_started_at__isnull=False) | Q(stripe_subscription_id__isnull=False)
        ).exists()
        trial_days = (
            0 if had_previous_subscription or subscription.trial_started_at or subscription.stripe_subscription_id
            else settings.SUBSCRIPTION_TRIAL_DAYS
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
    if trial_days:
        params["subscription_data"].update({
            "trial_period_days": trial_days,
            "trial_settings": {"end_behavior": {"missing_payment_method": "cancel"}},
        })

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

    subscription.stripe_checkout_session_id = session.id
    subscription.stripe_checkout_url = session.url
    subscription.save(update_fields=["stripe_checkout_session_id", "stripe_checkout_url", "updated_at"])
    if organization is not None and is_new:
        record_audit_event(
            organization=organization,
            actor=actor,
            action="subscription.checkout_started",
            resource_type="subscription",
            resource_id=subscription.pk,
            summary="Subscription checkout started",
            metadata={"plan": plan.slug, "trial_days": trial_days},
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
    subscription.stripe_subscription_id = stripe_id
    customer = getattr(remote_subscription, "customer", None)
    subscription.stripe_customer_id = getattr(customer, "id", customer) or subscription.stripe_customer_id
    subscription.current_period_starts_at = period_start
    subscription.current_period_ends_at = period_end
    subscription.trial_started_at = trial_start
    subscription.trial_expires_at = trial_end
    subscription.stripe_last_event_at = event_at or subscription.stripe_last_event_at
    if new_status in (Subscription.Status.CANCELED, Subscription.Status.EXPIRED):
        subscription.ended_at = timezone.now()
    subscription.save(update_fields=[
        "status", "stripe_subscription_id", "stripe_customer_id",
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
