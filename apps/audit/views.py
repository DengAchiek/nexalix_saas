"""Organization-restricted audit log viewer and filtered CSV export."""
import csv
from uuid import UUID

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View
from django.views.generic import ListView

from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .models import AuditEvent


def audit_events_for(organization, params):
    queryset = AuditEvent.objects.filter(organization=organization).select_related("actor")
    query = params.get("q", "").strip()
    action = params.get("action", "").strip().lower()
    resource_type = params.get("resource_type", "").strip().lower()
    actor = params.get("actor", "").strip()
    start = parse_date(params.get("start_date", ""))
    end = parse_date(params.get("end_date", ""))
    if query:
        queryset = queryset.filter(summary__icontains=query) | queryset.filter(resource_id__icontains=query)
        queryset = queryset.filter(organization=organization).select_related("actor")
    if action:
        queryset = queryset.filter(action=action[:48])
    if resource_type:
        queryset = queryset.filter(resource_type=resource_type[:48])
    if actor:
        try:
            actor_id = UUID(actor)
        except ValueError:
            queryset = queryset.filter(actor__email__icontains=actor)
        else:
            queryset = queryset.filter(actor_id=actor_id)
    if start:
        queryset = queryset.filter(created_at__date__gte=start)
    if end:
        queryset = queryset.filter(created_at__date__lte=end)
    return queryset


class AuditOrganizationMixin(LoginRequiredMixin):
    permission_required = "platform.audit.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"), status=Organization.Status.ACTIVE
        ).first()
        if self.organization is None:
            raise Http404
        if not user_has_organization_permission(request.user, self.organization, self.permission_required):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)


class AuditLogListView(AuditOrganizationMixin, ListView):
    template_name = "audit/list.html"
    context_object_name = "events"
    paginate_by = 50

    def get_queryset(self):
        return audit_events_for(self.organization, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = AuditEvent.objects.filter(organization=self.organization)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_action": self.request.GET.get("action", "").strip(),
            "selected_resource_type": self.request.GET.get("resource_type", "").strip(),
            "selected_actor": self.request.GET.get("actor", "").strip(),
            "start_date": self.request.GET.get("start_date", "").strip(),
            "end_date": self.request.GET.get("end_date", "").strip(),
            "actions": queryset.values_list("action", flat=True).distinct().order_by("action"),
            "resource_types": queryset.values_list("resource_type", flat=True).distinct().order_by("resource_type"),
        })
        return context


class AuditLogExportView(AuditOrganizationMixin, View):
    def get(self, request, *args, **kwargs):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="audit-log-{timezone.localdate().isoformat()}.csv"'
        writer = csv.writer(response)
        writer.writerow(["Timestamp", "Actor", "Action", "Resource type", "Resource ID", "Summary", "Remote address"])
        for event in audit_events_for(self.organization, request.GET).iterator():
            writer.writerow([
                timezone.localtime(event.created_at).isoformat(),
                event.actor.email if event.actor else "System",
                event.action, event.resource_type, event.resource_id,
                self._spreadsheet_safe(event.summary), event.remote_address or "",
            ])
        return response

    @staticmethod
    def _spreadsheet_safe(value):
        value = str(value or "")
        probe = value.lstrip(" \t\r\n")
        if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value
