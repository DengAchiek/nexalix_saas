"""Tenant-scoped dashboard for Nexalix Impact organizations."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from django.views.generic import TemplateView

from apps.core.tenant import set_active_organization
from apps.memberships.models import OrganizationMembership
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission
from apps.subscriptions.models import Subscription
from apps.impact.projects.models import Project
from apps.impact.activities.models import Activity
from apps.impact.monitoring.models import DataSubmission, Indicator
from apps.impact.beneficiaries.models import Beneficiary
from apps.impact.grants.models import Grant
from apps.impact.reporting.models import Report
from apps.impact.gis.models import ProgramLocation


class NGODashboardView(LoginRequiredMixin, TemplateView):
    template_name = "impact/dashboard.html"
    dashboard_permission = "impact.dashboard.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.NGO,
        ).first()
        if self.organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, self.organization, self.dashboard_permission
        ):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        organization = self.organization
        can_view_team = user_has_organization_permission(
            user, organization, "platform.members.view"
        )
        can_view_subscription = user_has_organization_permission(
            user, organization, "platform.subscription.view"
        )
        can_manage_settings = user_has_organization_permission(
            user, organization, "platform.organization.update"
        )
        can_view_projects = user_has_organization_permission(
            user, organization, "impact.projects.view"
        )
        can_view_activities = user_has_organization_permission(
            user, organization, "impact.activities.view"
        )
        can_view_monitoring = user_has_organization_permission(
            user, organization, "impact.monitoring.view"
        )
        can_view_beneficiaries = user_has_organization_permission(
            user, organization, "impact.beneficiaries.view"
        )
        can_view_grants = user_has_organization_permission(
            user, organization, "impact.grants.view"
        )
        can_view_reports = user_has_organization_permission(
            user, organization, "impact.reporting.view"
        )
        can_view_locations = user_has_organization_permission(
            user, organization, "impact.gis.view"
        )
        subscription = None
        if can_view_subscription:
            subscription = Subscription.objects.filter(
                organization=organization,
                status__in=[
                    Subscription.Status.PENDING,
                    Subscription.Status.TRIALING,
                    Subscription.Status.ACTIVE,
                    Subscription.Status.PAST_DUE,
                ],
            ).select_related("plan").first()

        context.update({
            "organization": organization,
            "team_member_count": OrganizationMembership.objects.filter(
                organization=organization,
                status=OrganizationMembership.Status.ACTIVE,
            ).count() if can_view_team else None,
            "recent_memberships": OrganizationMembership.objects.filter(
                organization=organization,
                status=OrganizationMembership.Status.ACTIVE,
            ).select_related("user").order_by("-joined_at")[:5] if can_view_team else [],
            "subscription": subscription,
            "can_view_team": can_view_team,
            "can_view_subscription": can_view_subscription,
            "can_manage_settings": can_manage_settings,
            "can_view_projects": can_view_projects,
            "can_create_project": user_has_organization_permission(
                user, organization, "impact.projects.create"
            ),
            "project_count": Project.objects.filter(organization=organization).count()
            if can_view_projects else None,
            "active_project_count": Project.objects.filter(
                organization=organization, status=Project.Status.ACTIVE
            ).count() if can_view_projects else None,
            "recent_projects": Project.objects.filter(organization=organization)
            .prefetch_related("objectives", "members")[:5] if can_view_projects else [],
            "activity_count": Activity.objects.filter(organization=organization).count()
            if can_view_activities else None,
            "active_activity_count": Activity.objects.filter(
                organization=organization,
                status__in=[Activity.Status.PLANNED, Activity.Status.IN_PROGRESS, Activity.Status.BLOCKED],
            ).count() if can_view_activities else None,
            "recent_activities": Activity.objects.filter(organization=organization)
            .select_related("project", "assigned_to__user")[:5] if can_view_activities else [],
            "can_view_activities": can_view_activities,
            "can_create_activity": user_has_organization_permission(
                user, organization, "impact.activities.create"
            ),
            "can_view_monitoring": can_view_monitoring,
            "can_create_indicator": user_has_organization_permission(
                user, organization, "impact.monitoring.create"
            ),
            "active_indicator_count": Indicator.objects.filter(
                organization=organization, is_active=True
            ).count() if can_view_monitoring else None,
            "pending_result_count": DataSubmission.objects.filter(
                organization=organization, status=DataSubmission.Status.PENDING
            ).count() if can_view_monitoring else None,
            "can_view_beneficiaries": can_view_beneficiaries,
            "can_create_beneficiary": user_has_organization_permission(
                user, organization, "impact.beneficiaries.create"
            ),
            "beneficiary_count": Beneficiary.objects.filter(
                organization=organization, status=Beneficiary.Status.ACTIVE
            ).count() if can_view_beneficiaries else None,
            "can_view_grants": can_view_grants,
            "can_create_grant": user_has_organization_permission(
                user, organization, "impact.grants.create"
            ),
            "grant_count": Grant.objects.filter(organization=organization).count()
            if can_view_grants else None,
            "active_grant_count": Grant.objects.filter(
                organization=organization, status__in=[Grant.Status.AWARDED, Grant.Status.ACTIVE]
            ).count() if can_view_grants else None,
            "can_view_reports": can_view_reports,
            "can_create_report": user_has_organization_permission(
                user, organization, "impact.reporting.create"
            ),
            "report_count": Report.objects.filter(organization=organization).count()
            if can_view_reports else None,
            "can_view_locations": can_view_locations,
            "can_create_location": user_has_organization_permission(
                user, organization, "impact.gis.create"
            ),
            "location_count": ProgramLocation.objects.filter(
                organization=organization, is_active=True
            ).count() if can_view_locations else None,
            "today": timezone.localdate(),
        })
        return context
