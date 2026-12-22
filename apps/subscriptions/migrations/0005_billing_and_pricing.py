from decimal import Decimal

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


PLAN_TERMS = {
    "free-trial": {
        "description": "A 10-day trial of the selected Nexalix workspace plan.",
        "monthly_price": None,
        "currency_code": "USD",
        "trial_duration_days": 10,
    },
    "starter": {
        "description": "A practical starting plan for a personal workspace or small team.",
        "monthly_price": Decimal("5.00"),
        "currency_code": "USD",
        "trial_duration_days": None,
    },
    "professional": {
        "description": "More capability for teams growing their day-to-day operations.",
        "monthly_price": Decimal("10.00"),
        "currency_code": "USD",
        "trial_duration_days": None,
    },
    "business": {
        "description": "A broader operating plan for established teams and organizations.",
        "monthly_price": Decimal("15.00"),
        "currency_code": "USD",
        "trial_duration_days": None,
    },
    "enterprise": {
        "description": "Organization-scale Nexalix access for larger teams.",
        "monthly_price": Decimal("20.00"),
        "currency_code": "USD",
        "trial_duration_days": None,
    },
}


def configure_plan_terms(apps, schema_editor):
    SubscriptionPlan = apps.get_model("subscriptions", "SubscriptionPlan")
    for slug, values in PLAN_TERMS.items():
        SubscriptionPlan.objects.filter(slug=slug).update(**values, annual_price=None)


def reverse_plan_terms(apps, schema_editor):
    SubscriptionPlan = apps.get_model("subscriptions", "SubscriptionPlan")
    SubscriptionPlan.objects.filter(slug__in=PLAN_TERMS).update(
        monthly_price=None,
        annual_price=None,
        currency_code="",
        trial_duration_days=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("subscriptions", "0004_subscriptionplan_currency_code"),
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="subscription",
            name="organization",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="subscriptions",
                to="organizations.organization",
            ),
        ),
        migrations.AddField(
            model_name="subscription",
            name="user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="personal_subscriptions",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="subscription",
            name="stripe_customer_id",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="subscription",
            name="stripe_subscription_id",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="subscription",
            name="stripe_checkout_session_id",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="subscription",
            name="stripe_checkout_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="subscription",
            name="stripe_last_event_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="subscription",
            constraint=models.CheckConstraint(
                condition=(
                    Q(organization__isnull=False, user__isnull=True)
                    | Q(organization__isnull=True, user__isnull=False)
                ),
                name="subscription_has_single_owner",
            ),
        ),
        migrations.AddConstraint(
            model_name="subscription",
            constraint=models.UniqueConstraint(
                fields=("user",),
                condition=Q(user__isnull=False, status__in=["pending", "trialing", "active", "past_due"]),
                name="uniq_user_current_subscription",
            ),
        ),
        migrations.AddConstraint(
            model_name="subscription",
            constraint=models.UniqueConstraint(
                fields=("stripe_subscription_id",),
                condition=Q(stripe_subscription_id__isnull=False),
                name="uniq_stripe_subscription_id",
            ),
        ),
        migrations.RunPython(configure_plan_terms, reverse_plan_terms),
    ]
