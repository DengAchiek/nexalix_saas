"""Subscription plans and organization subscription history."""
from uuid import uuid4

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class SubscriptionPlan(models.Model):
    """A catalog entry; unconfirmed prices and limits stay unset."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=100)
    sort_order = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)
    monthly_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    annual_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    currency_code = models.CharField(max_length=3, blank=True)
    features = models.JSONField(default=list, blank=True)
    user_limit = models.PositiveIntegerField(blank=True, null=True)
    storage_limit_mb = models.PositiveIntegerField(blank=True, null=True)
    trial_duration_days = models.PositiveIntegerField(blank=True, null=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Subscription(models.Model):
    """Subscription history for either a personal account or organization."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending billing setup"
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELED = "canceled", "Canceled"
        EXPIRED = "expired", "Expired"

    class BillingCycle(models.TextChoices):
        TRIAL = "trial", "Free trial"
        MONTHLY = "monthly", "Monthly"
        ANNUAL = "annual", "Annual"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        related_name="subscriptions",
        blank=True,
        null=True,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="personal_subscriptions",
        blank=True,
        null=True,
    )
    plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="subscriptions",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    billing_cycle = models.CharField(max_length=8, choices=BillingCycle.choices)
    started_at = models.DateTimeField()
    current_period_starts_at = models.DateTimeField(blank=True, null=True)
    current_period_ends_at = models.DateTimeField(blank=True, null=True)
    trial_started_at = models.DateTimeField(blank=True, null=True)
    trial_expires_at = models.DateTimeField(blank=True, null=True)
    ended_at = models.DateTimeField(blank=True, null=True)
    pending_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="pending_subscriptions",
        blank=True,
        null=True,
    )
    pending_billing_cycle = models.CharField(
        max_length=8,
        choices=BillingCycle.choices,
        blank=True,
    )
    stripe_customer_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_checkout_session_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_checkout_url = models.URLField(max_length=500, blank=True)
    stripe_last_event_at = models.DateTimeField(blank=True, null=True)
    payment_provider = models.CharField(max_length=16, blank=True)
    paypal_subscription_id = models.CharField(max_length=255, blank=True, null=True)
    paypal_approval_url = models.URLField(max_length=500, blank=True)
    paypal_last_event_at = models.DateTimeField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="subscriptions_created",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(organization__isnull=False, user__isnull=True)
                    | Q(organization__isnull=True, user__isnull=False)
                ),
                name="subscription_has_single_owner",
            ),
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(status__in=["pending", "trialing", "active", "past_due"]),
                name="uniq_org_current_subscription",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(user__isnull=False, status__in=["pending", "trialing", "active", "past_due"]),
                name="uniq_user_current_subscription",
            ),
            models.UniqueConstraint(
                fields=["stripe_subscription_id"],
                condition=Q(stripe_subscription_id__isnull=False),
                name="uniq_stripe_subscription_id",
            ),
            models.UniqueConstraint(
                fields=["paypal_subscription_id"],
                condition=Q(paypal_subscription_id__isnull=False),
                name="uniq_paypal_subscription_id",
            ),
            models.CheckConstraint(
                condition=(Q(pending_plan__isnull=True, pending_billing_cycle="")
                           | Q(pending_plan__isnull=False, pending_billing_cycle__in=["monthly", "annual"])),
                name="subscription_pending_change_complete",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="sub_org_status_idx"),
            models.Index(fields=["status", "trial_expires_at"], name="sub_status_trial_idx"),
        ]

    def __str__(self):
        owner = self.organization or self.user or "Unknown account"
        return f"{owner} — {self.plan} ({self.get_status_display()})"


class MobileMoneyPayment(models.Model):
    """One customer-approved mobile-wallet collection for one plan month."""

    class Provider(models.TextChoices):
        MPESA = "mpesa", "M-Pesa"
        AIRTEL = "airtel", "Airtel Money"
        MTN = "mtn", "MTN MoMo"

    class Status(models.TextChoices):
        QUOTED = "quoted", "Awaiting customer confirmation"
        INITIATING = "initiating", "Sending payment request"
        PENDING = "pending", "Waiting for wallet approval"
        INITIATION_UNKNOWN = "init_unknown", "Payment request needs reconciliation"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.CASCADE,
        related_name="mobile_money_payments",
        blank=True,
        null=True,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mobile_money_payments",
        blank=True,
        null=True,
    )
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.SET_NULL,
        related_name="mobile_money_payments",
        blank=True,
        null=True,
    )
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT)
    provider = models.CharField(max_length=12, choices=Provider.choices)
    country_code = models.CharField(max_length=2)
    currency_code = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=16, decimal_places=0)
    usd_amount = models.DecimalField(max_digits=10, decimal_places=2)
    exchange_rate = models.DecimalField(max_digits=20, decimal_places=10)
    exchange_rate_as_of = models.DateTimeField()
    phone_number = models.CharField(max_length=20, blank=True)
    phone_last_four = models.CharField(max_length=4)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUOTED)
    provider_reference = models.CharField(max_length=255, blank=True, null=True)
    provider_receipt = models.CharField(max_length=255, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="mobile_money_payments_created",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(organization__isnull=False, user__isnull=True)
                    | Q(organization__isnull=True, user__isnull=False)
                ),
                name="mobile_money_payment_has_single_owner",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_reference"],
                condition=Q(provider_reference__isnull=False),
                name="uniq_mobile_money_provider_reference",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"], name="mobile_payment_status_idx"),
        ]

    def __str__(self):
        owner = self.organization or self.user or "Unknown account"
        return f"{owner} — {self.provider} {self.currency_code} {self.amount} ({self.status})"


class SubscriptionHistory(models.Model):
    """Append-only record of subscription and plan-change events."""

    class EventType(models.TextChoices):
        CREATED = "created", "Subscription assigned"
        PLAN_CHANGE_REQUESTED = "plan_change_requested", "Plan change requested"
        PLAN_CHANGED = "plan_changed", "Plan changed"
        STATUS_CHANGED = "status_changed", "Status changed"
        CANCELED = "canceled", "Subscription canceled"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        related_name="history",
    )
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    previous_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="history_previous",
        blank=True,
        null=True,
    )
    new_plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="history_new",
        blank=True,
        null=True,
    )
    previous_status = models.CharField(max_length=12, choices=Subscription.Status.choices, blank=True)
    new_status = models.CharField(max_length=12, choices=Subscription.Status.choices, blank=True)
    previous_billing_cycle = models.CharField(
        max_length=8,
        choices=Subscription.BillingCycle.choices,
        blank=True,
    )
    new_billing_cycle = models.CharField(
        max_length=8,
        choices=Subscription.BillingCycle.choices,
        blank=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="subscription_history_events",
        blank=True,
        null=True,
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["subscription", "created_at"], name="subhist_sub_created_idx"),
        ]

    def __str__(self):
        return f"{self.subscription.organization}: {self.get_event_type_display()}"
