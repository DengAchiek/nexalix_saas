from django.apps import AppConfig


class BusinessInventoryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business.inventory"
    label = "business_inventory"
    verbose_name = "Inventory"
