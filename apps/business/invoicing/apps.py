from django.apps import AppConfig


class BusinessInvoicingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business.invoicing"
    label = "business_invoicing"
    verbose_name = "Invoicing"
