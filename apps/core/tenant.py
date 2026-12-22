"""Active organization session helpers."""
from functools import wraps
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404

from apps.memberships.models import OrganizationMembership
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization

ACTIVE_ORGANIZATION_SESSION_KEY = "active_organization_id"


def get_active_organization(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return None

    organization_id = request.session.get(ACTIVE_ORGANIZATION_SESSION_KEY)
    if not organization_id:
        return None
    try:
        organization_id = UUID(str(organization_id))
    except (TypeError, ValueError, AttributeError):
        request.session.pop(ACTIVE_ORGANIZATION_SESSION_KEY, None)
        return None

    organization = organizations_for(user).filter(
        pk=organization_id,
        status=Organization.Status.ACTIVE,
    ).first()
    if organization is None:
        request.session.pop(ACTIVE_ORGANIZATION_SESSION_KEY, None)
    return organization


def get_active_membership(request):
    organization = getattr(request, "active_organization", None) or get_active_organization(request)
    if organization is None:
        return None
    return OrganizationMembership.objects.filter(
        organization=organization,
        user=request.user,
        status=OrganizationMembership.Status.ACTIVE,
    ).select_related("organization", "user").first()


def set_active_organization(request, organization):
    """Select an organization only after checking the user's active membership."""
    if not organizations_for(request.user).filter(
        pk=organization.pk,
        status=Organization.Status.ACTIVE,
    ).exists():
        raise Http404
    request.session[ACTIVE_ORGANIZATION_SESSION_KEY] = str(organization.pk)
    request.active_organization = organization
    return organization


def tenant_queryset(queryset, request, organization_field="organization"):
    """Restrict an organization-owned queryset to the validated active tenant."""
    organization = get_active_organization(request)
    if organization is None:
        return queryset.none()
    if organization_field.endswith("_id"):
        lookup = organization_field
    else:
        lookup = f"{organization_field}__id"
    return queryset.filter(**{lookup: organization.pk})


def tenant_object_or_404(queryset, request, pk, organization_field="organization"):
    """Resolve a record only within the current tenant's queryset."""
    return get_object_or_404(tenant_queryset(queryset, request, organization_field), pk=pk)


def organization_permission_required(permission_code):
    """Require an active tenant membership holding a named capability."""
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            organization = get_active_organization(request)
            if organization is None:
                raise Http404
            from apps.permissions.services import user_has_organization_permission

            if not user_has_organization_permission(request.user, organization, permission_code):
                raise PermissionDenied
            request.active_organization = organization
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


class ActiveOrganizationRequiredMixin(LoginRequiredMixin):
    """Attach the validated active organization to an authenticated view."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.active_organization = get_active_organization(request)
        if self.active_organization is None:
            raise Http404
        request.active_organization = self.active_organization
        return super().dispatch(request, *args, **kwargs)


class OrganizationPermissionRequiredMixin(LoginRequiredMixin):
    """Enforce a permission code on a class-based view."""

    permission_required = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.active_organization = get_active_organization(request)
        if self.active_organization is None:
            raise Http404
        from apps.permissions.services import user_has_organization_permission

        if not self.permission_required or not user_has_organization_permission(
            request.user,
            self.active_organization,
            self.permission_required,
        ):
            raise PermissionDenied
        request.active_organization = self.active_organization
        return super().dispatch(request, *args, **kwargs)


class OrganizationScopedQuerysetMixin:
    """Filter a view's queryset by the active organization foreign key."""

    organization_field = "organization"

    def get_queryset(self):
        queryset = super().get_queryset()
        return tenant_queryset(queryset, self.request, self.organization_field)
