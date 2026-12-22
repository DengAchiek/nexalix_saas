from django.apps import AppConfig


class BusinessCustomersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business.customers"
    label = "business_customers"
    verbose_name = "Customers"
