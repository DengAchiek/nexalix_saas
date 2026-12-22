"""Subscription lifecycle operations and plan entitlement checks."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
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
