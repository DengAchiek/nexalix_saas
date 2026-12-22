from django.db import migrations


PLANS = [
    ("free-trial", "Free trial", "Explore Nexalix before choosing a paid plan.", 10),
    ("starter", "Starter", "Plan terms will be published when pricing is confirmed.", 20),
    ("professional", "Professional", "Plan terms will be published when pricing is confirmed.", 30),
    ("business", "Business", "Plan terms will be published when pricing is confirmed.", 40),
    ("enterprise", "Enterprise", "Contact Nexalix for enterprise plan details.", 50),
]


def seed_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model("subscriptions", "SubscriptionPlan")
    for slug, name, description, sort_order in PLANS:
        SubscriptionPlan.objects.update_or_create(
            slug=slug,
            defaults={
                "name": name,
                "sort_order": sort_order,
                "description": description,
                "monthly_price": None,
                "annual_price": None,
                "features": [],
                "user_limit": None,
                "storage_limit_mb": None,
                "trial_duration_days": None,
                "is_active": True,
            },
        )


def remove_seed_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model("subscriptions", "SubscriptionPlan")
    SubscriptionPlan.objects.filter(slug__in=[item[0] for item in PLANS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("subscriptions", "0003_alter_subscriptionplan_options_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_plans, remove_seed_plans),
    ]
