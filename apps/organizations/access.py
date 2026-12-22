"""Membership- and permission-scoped organization query helpers."""
from django.db.models import Exists, OuterRef, Q

from apps.memberships.models import MembershipRole, OrganizationMembership

from .models import Organization


def organizations_for(user):
    if not user.is_authenticated:
        return Organization.objects.none()
    account_type = getattr(user, "account_type", None)
    if not user.is_staff and account_type not in Organization.Type.values:
        return Organization.objects.none()
    queryset = Organization.objects.filter(
        memberships__user=user,
        memberships__status=OrganizationMembership.Status.ACTIVE,
    )
    if not user.is_staff:
        queryset = queryset.filter(organization_type=account_type)
    return queryset.distinct()


def organizations_with_permission_for(user, permission_code):
    if not user.is_authenticated:
        return Organization.objects.none()
    assignments = MembershipRole.objects.filter(
        membership__organization_id=OuterRef("pk"),
        membership__user=user,
        membership__status=OrganizationMembership.Status.ACTIVE,
        role__organization_id=OuterRef("pk"),
        role__permissions__code=permission_code,
    )
    return organizations_for(user).filter(status=Organization.Status.ACTIVE).annotate(
        _has_requested_permission=Exists(assignments)
    ).filter(
        Q(created_by=user) | Q(_has_requested_permission=True)
    ).distinct()


def managed_organizations_for(user):
    return organizations_with_permission_for(user, "platform.organization.update")
