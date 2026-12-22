"""Role and tenant-scoped SME analytics pages and CSV export."""
import csv
from datetime import date

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.business.finance.models import Transaction
from apps.business.invoicing.models import Invoice
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import AnalyticsDateRangeForm
from .services import build_analytics_summary


def default_range(today):
    serial = today.year * 12 + today.month - 1
    year, month = divmod(serial - 5, 12)
    return date(year, month + 1, 1), today


class AnalyticsOrganizationMixin(LoginRequiredMixin):
    permission_required = "business.analytics.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.SME,
        ).first()
        if self.organization is None:
            raise Http404
        if not user_has_organization_permission(request.user, self.organization, self.permission_required):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def get_date_form(self):
        start, end = default_range(timezone.localdate())
        if "start_date" not in self.request.GET and "end_date" not in self.request.GET:
            data = {"start_date": start.isoformat(), "end_date": end.isoformat()}
        else:
            data = self.request.GET
        return AnalyticsDateRangeForm(data)


class BusinessAnalyticsView(AnalyticsOrganizationMixin, TemplateView):
    template_name = "business/analytics/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = self.get_date_form()
        if form.is_valid():
            start_date = form.cleaned_data["start_date"]
            end_date = form.cleaned_data["end_date"]
        else:
            start_date, end_date = default_range(timezone.localdate())
        permissions = self.get_data_permissions()
        summary = build_analytics_summary(self.organization, start_date, end_date, **permissions)
        context.update({
            "organization": self.organization,
            "form": form,
            "start_date": start_date,
            "end_date": end_date,
            "summary": summary,
            **permissions,
        })
        return context

    def get_data_permissions(self):
        user = self.request.user
        return {
            "can_view_invoices": user_has_organization_permission(
                user, self.organization, "business.invoicing.view"
            ),
            "can_view_finance": user_has_organization_permission(
                user, self.organization, "business.finance.view"
            ),
            "can_view_customers": user_has_organization_permission(
                user, self.organization, "business.customers.view"
            ),
        }


class BusinessAnalyticsExportView(AnalyticsOrganizationMixin, View):
    def get(self, request, *args, **kwargs):
        form = self.get_date_form()
        if not form.is_valid():
            return HttpResponseBadRequest("Choose a valid date range of no more than one year.")
        start_date = form.cleaned_data["start_date"]
        end_date = form.cleaned_data["end_date"]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="business-analytics-{start_date.isoformat()}-to-{end_date.isoformat()}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(["Record type", "Date", "Reference", "Status or kind", "Customer or description", "Currency", "Amount"])
        can_view_invoices = user_has_organization_permission(
            request.user, self.organization, "business.invoicing.view"
        )
        can_view_finance = user_has_organization_permission(
            request.user, self.organization, "business.finance.view"
        )
        invoices = Invoice.objects.filter(
            organization=self.organization,
            issue_date__range=(start_date, end_date),
        ).exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.VOID]).order_by("issue_date", "invoice_number") if can_view_invoices else Invoice.objects.none()
        for invoice in invoices.iterator():
            writer.writerow([
                "Invoice", invoice.issue_date.isoformat(), self._safe(invoice.invoice_number),
                invoice.get_status_display(), self._safe(invoice.customer_name), invoice.currency_code,
                f"{invoice.total_amount:.2f}",
            ])
        transactions = Transaction.objects.filter(
            organization=self.organization,
            transaction_date__range=(start_date, end_date),
        ).order_by("transaction_date", "created_at") if can_view_finance else Transaction.objects.none()
        for transaction in transactions.iterator():
            writer.writerow([
                "Finance transaction", transaction.transaction_date.isoformat(), self._safe(transaction.reference),
                transaction.get_kind_display(), self._safe(transaction.description), transaction.currency_code,
                f"{transaction.amount:.2f}" if transaction.kind == Transaction.Kind.INCOME else f"-{transaction.amount:.2f}",
            ])
        return response

    @staticmethod
    def _safe(value):
        value = str(value or "")
        probe = value.lstrip(" \t\r\n")
        if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value
