from django.apps import AppConfig


class BusinessSuppliersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business.suppliers"
    label = "business_suppliers"
    verbose_name = "Suppliers"
