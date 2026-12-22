"""Tenant-scoped dashboard for Nexalix Business organizations."""
from datetime import date

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F
from django.db.models.functions import TruncMonth
from django.http import Http404
from django.utils import timezone
from django.views.generic import TemplateView

from apps.business.customers.models import Customer
from apps.business.finance.models import Transaction
from apps.business.invoicing.models import Invoice
from apps.business.suppliers.models import PurchaseOrder, Supplier
from apps.business.inventory.services import products_with_stock
from apps.core.tenant import set_active_organization
from apps.memberships.models import OrganizationMembership
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission


class SMEDashboardView(LoginRequiredMixin, TemplateView):
    template_name = "business/dashboard.html"
    dashboard_permission = "business.dashboard.view"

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
        today = timezone.localdate()
        can_view_customers = user_has_organization_permission(
            user, organization, "business.customers.view"
        )
        can_view_invoices = user_has_organization_permission(
            user, organization, "business.invoicing.view"
        )
        can_view_finance = user_has_organization_permission(
            user, organization, "business.finance.view"
        )
        can_view_suppliers = user_has_organization_permission(
            user, organization, "business.suppliers.view"
        )
        can_view_inventory = user_has_organization_permission(
            user, organization, "business.inventory.view"
        )
        inventory_queryset = products_with_stock(organization) if can_view_inventory else None
        can_view_team = user_has_organization_permission(
            user, organization, "platform.members.view"
        )

        invoice_queryset = Invoice.objects.filter(organization=organization)
        open_statuses = [Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID]
        invoice_data = {
            "customer_count": Customer.objects.filter(
                organization=organization
            ).count() if can_view_customers else None,
            "open_invoice_count": invoice_queryset.filter(
                status__in=open_statuses
            ).count() if can_view_invoices else None,
            "overdue_invoice_count": invoice_queryset.filter(
                status__in=open_statuses,
                due_date__lt=today,
            ).count() if can_view_invoices else None,
            "team_member_count": OrganizationMembership.objects.filter(
                organization=organization,
                status=OrganizationMembership.Status.ACTIVE,
            ).count() if can_view_team else None,
            "supplier_count": Supplier.objects.filter(organization=organization).count()
            if can_view_suppliers else None,
            "open_purchase_order_count": PurchaseOrder.objects.filter(
                organization=organization,
                status__in=[PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL],
            ).count() if can_view_suppliers else None,
            "product_count": inventory_queryset.count() if can_view_inventory else None,
            "low_stock_count": inventory_queryset.filter(
                stock_on_hand__lte=F("reorder_level")
            ).count() if can_view_inventory else None,
            "recent_invoices": invoice_queryset.select_related("customer").order_by(
                "-created_at"
            )[:6] if can_view_invoices else [],
        }

        month_starts = self._last_month_starts(today, 6)
        month_counts = {}
        if can_view_invoices:
            first_month = month_starts[0]
            month_counts = {
                row["month"].strftime("%Y-%m"): row["total"]
                for row in invoice_queryset.filter(
                    issue_date__gte=first_month,
                    issue_date__lte=today,
                ).exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.VOID])
                .annotate(month=TruncMonth("issue_date"))
                .values("month")
                .annotate(total=Count("pk"))
            }
        max_count = max(month_counts.values(), default=0)
        invoice_activity = [
            {
                "label": month.strftime("%b"),
                "count": month_counts.get(month.strftime("%Y-%m"), 0),
                "height": max(
                    6,
                    round(month_counts.get(month.strftime("%Y-%m"), 0) * 100 / max_count)
                    if max_count else 6,
                ),
            }
            for month in month_starts
        ]

        context.update({
            "organization": organization,
            **invoice_data,
            "invoice_activity": invoice_activity,
            "recent_transactions": Transaction.objects.filter(
                organization=organization
            ).order_by("-transaction_date", "-created_at")[:5] if can_view_finance else [],
            "can_view_customers": can_view_customers,
            "can_view_invoices": can_view_invoices,
            "can_view_finance": can_view_finance,
            "can_view_team": can_view_team,
            "can_create_customer": user_has_organization_permission(
                user, organization, "business.customers.create"
            ),
            "can_create_invoice": user_has_organization_permission(
                user, organization, "business.invoicing.create"
            ),
            "can_view_suppliers": can_view_suppliers,
            "can_create_supplier": user_has_organization_permission(
                user, organization, "business.suppliers.create"
            ),
            "can_create_purchase_order": user_has_organization_permission(
                user, organization, "business.suppliers.create"
            ),
            "can_view_inventory": can_view_inventory,
            "can_create_product": user_has_organization_permission(
                user, organization, "business.inventory.create"
            ),
        })
        return context

    @staticmethod
    def _last_month_starts(today, count):
        serial = today.year * 12 + today.month - 1
        return [
            date(year, month + 1, 1)
            for year, month in (
                divmod(serial - offset, 12) for offset in reversed(range(count))
            )
        ]
