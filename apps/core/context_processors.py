from django.conf import settings
from django.db.models import Q

from apps.memberships.models import OrganizationMembership
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.models import RolePermission
from apps.notifications.models import Notification

NAV_PERMISSION_CODES = {
    "team": "platform.members.view",
    "subscription": "platform.subscription.view",
    "audit": "platform.audit.view",
    "settings": "platform.organization.update",
    "business_dashboard": "business.dashboard.view",
    "business_customers": "business.customers.view",
    "business_suppliers": "business.suppliers.view",
    "business_inventory": "business.inventory.view",
    "business_invoicing": "business.invoicing.view",
    "business_finance": "business.finance.view",
    "business_analytics": "business.analytics.view",
    "impact_dashboard": "impact.dashboard.view",
    "impact_projects": "impact.projects.view",
    "impact_activities": "impact.activities.view",
    "impact_monitoring": "impact.monitoring.view",
    "impact_beneficiaries": "impact.beneficiaries.view",
    "impact_grants": "impact.grants.view",
    "impact_reporting": "impact.reporting.view",
    "impact_gis": "impact.gis.view",
}

def branding(request):
    """Expose branding, organization switching, and active-tenant navigation access."""
    context = {
        "nexalix": settings.NEXALIX,
        "active_organization": None,
        "available_organizations": [],
        "nav_access": {key: False for key in NAV_PERMISSION_CODES},
        "impact_sidebar_modules": [
        ],
        "notification_items": [],
        "unread_notification_count": 0,
    }
    if request.user.is_authenticated:
        active_organization = getattr(request, "active_organization", None)
        membership = getattr(request, "active_membership", None)
        match = getattr(request, "resolver_match", None)
        route_organization_id = None
        if match:
            route_organization_id = match.kwargs.get("organization_id")
            if route_organization_id is None and match.namespace == "organizations":
                route_organization_id = match.kwargs.get("pk")
        if route_organization_id:
            route_organization = organizations_for(request.user).filter(
                pk=route_organization_id,
                status=Organization.Status.ACTIVE,
            ).first()
            if route_organization:
                active_organization = route_organization
                membership = OrganizationMembership.objects.filter(
                    organization=route_organization,
                    user=request.user,
                    status=OrganizationMembership.Status.ACTIVE,
                ).select_related("organization", "user").first()
        context["active_organization"] = active_organization
        context["available_organizations"] = organizations_for(request.user).filter(
            status=Organization.Status.ACTIVE
        ).order_by("name")
        accessible_organizations = context["available_organizations"]
        notification_queryset = Notification.objects.filter(recipient=request.user).filter(
            Q(organization__isnull=True) | Q(organization__in=accessible_organizations)
        ).select_related("organization", "actor")
        context["notification_items"] = notification_queryset[:5]
        context["unread_notification_count"] = notification_queryset.filter(
            read_at__isnull=True
        ).count()
        if membership:
            if membership.is_owner:
                granted = set(NAV_PERMISSION_CODES.values())
            else:
                granted = set(
                    RolePermission.objects.filter(
                        role__organization_id=membership.organization_id,
                        role__membership_roles__membership=membership,
                        permission__code__in=NAV_PERMISSION_CODES.values(),
                    ).values_list("permission__code", flat=True).distinct()
                )
            context["nav_access"] = {
                key: code in granted for key, code in NAV_PERMISSION_CODES.items()
            }
    return context
