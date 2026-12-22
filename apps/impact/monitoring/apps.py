from django.apps import AppConfig


class ImpactMonitoringConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.impact.monitoring"
    label = "impact_monitoring"
    verbose_name = "Monitoring, Evaluation and Learning"
