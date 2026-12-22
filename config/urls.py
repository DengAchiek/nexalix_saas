"""Root URL configuration. Each app owns its own urls.py and namespace."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.urls import include, path

from apps.core import health

urlpatterns = [
    path("health/live", health.live, name="health-live"),
    path("health/ready", health.ready, name="health-ready"),
    path("admin/", admin.site.urls),
    path(
        "organizations/<uuid:organization_id>/audit/",
        include("apps.audit.urls"),
    ),
    path("notifications/", include("apps.notifications.urls")),
    path(
        "organizations/<uuid:organization_id>/business/dashboard/",
        include("apps.business.dashboard.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/dashboard/",
        include("apps.impact.dashboard.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/projects/",
        include("apps.impact.projects.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/activities/",
        include("apps.impact.activities.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/monitoring/",
        include("apps.impact.monitoring.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/beneficiaries/",
        include("apps.impact.beneficiaries.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/grants/",
        include("apps.impact.grants.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/reports/",
        include("apps.impact.reporting.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/impact/locations/",
        include("apps.impact.gis.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/customers/",
        include("apps.business.customers.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/suppliers/",
        include("apps.business.suppliers.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/inventory/",
        include("apps.business.inventory.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/finance/",
        include("apps.business.finance.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/invoices/",
        include("apps.business.invoicing.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/business/analytics/",
        include("apps.business.analytics.urls"),
    ),
    path("accounts/", include("apps.accounts.urls")),
    path("", include("apps.memberships.urls")),
    path("organizations/", include("apps.organizations.urls")),
    path("", include("apps.subscriptions.urls")),
    path("", include("apps.website.urls")),
]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
