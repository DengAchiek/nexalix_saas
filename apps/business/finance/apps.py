from django.apps import AppConfig


class BusinessFinanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business.finance"
    label = "business_finance"
    verbose_name = "Finance"
