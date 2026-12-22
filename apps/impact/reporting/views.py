"""Snapshot-based programme report generation and exports."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import CreateView, DetailView, ListView, View

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ReportForm
from .models import Report
from .services import build_project_snapshot, report_csv_response, report_pdf_response


class ReportOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.reporting.view"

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
            request.user, self.organization, self.permission_required
        ):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def report_queryset(self):
        return Report.objects.filter(organization=self.organization).select_related("project", "created_by")

    def report_url(self, report):
        return reverse(
            "impact_reporting:detail",
            kwargs={"organization_id": self.organization.pk, "report_id": report.pk},
        )


class ReportListView(ReportOrganizationMixin, ListView):
    template_name = "impact/reporting/list.html"
    context_object_name = "reports"
    paginate_by = 20

    def get_queryset(self):
        return self.report_queryset()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "can_create_report": user_has_organization_permission(
                self.request.user, self.organization, "impact.reporting.create"
            ),
        })
        return context


class ReportCreateView(ReportOrganizationMixin, CreateView):
    permission_required = "impact.reporting.create"
    form_class = ReportForm
    template_name = "impact/reporting/form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        project = form.cleaned_data["project"]
        self.object = Report.objects.create(
            organization=self.organization,
            project=project,
            title=form.cleaned_data["title"],
            period_start=form.cleaned_data["period_start"],
            period_end=form.cleaned_data["period_end"],
            snapshot=build_project_snapshot(
                project, form.cleaned_data["period_start"], form.cleaned_data["period_end"]
            ),
            created_by=self.request.user,
        )
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.report.generated", resource_type="impact.report",
            resource_id=self.object.pk, summary="Programme report generated",
            metadata={"project_id": project.pk},
        )
        messages.success(self.request, "Programme report generated.")
        return redirect(self.report_url(self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ReportDetailView(ReportOrganizationMixin, DetailView):
    template_name = "impact/reporting/detail.html"
    context_object_name = "report"
    pk_url_kwarg = "report_id"

    def get_queryset(self):
        return self.report_queryset()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ReportExportView(ReportOrganizationMixin, View):
    format_name = "csv"

    def get(self, request, *args, **kwargs):
        report = self.report_queryset().filter(pk=kwargs.get("report_id")).first()
        if report is None:
            raise Http404
        if self.format_name == "pdf":
            return report_pdf_response(report)
        return report_csv_response(report)


class ReportCsvView(ReportExportView):
    format_name = "csv"


class ReportPdfView(ReportExportView):
    format_name = "pdf"
