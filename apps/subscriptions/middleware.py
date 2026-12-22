"""Gate organization product routes on a live trial or paid subscription."""
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin

from apps.organizations.access import organizations_for
from apps.organizations.models import Organization

from .services import usable_subscription_for


class SubscriptionAccessMiddleware(MiddlewareMixin):
    """Redirect tenant product requests to billing when entitlement has ended."""

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None

        view_class = getattr(view_func, "view_class", None)
        permission_code = (
            getattr(view_class, "permission_required", None)
            or getattr(view_class, "dashboard_permission", None)
        )
        if not permission_code or not permission_code.startswith(("business.", "impact.")):
            return None

        organization_id = view_kwargs.get("organization_id")
        if not organization_id:
            return None
        expected_type = (
            Organization.Type.SME if permission_code.startswith("business.")
            else Organization.Type.NGO
        )
        organization = organizations_for(user).filter(
            pk=organization_id,
            status=Organization.Status.ACTIVE,
            organization_type=expected_type,
        ).first()
        if organization is None or usable_subscription_for(organization) is not None:
            return None

        return redirect(
            reverse("subscriptions:current", kwargs={"organization_id": organization.pk})
        )
