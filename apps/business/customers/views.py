"""Tenant-scoped customer list, detail, edit and export views."""
import csv

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import CustomerForm
from .models import Customer, CustomerEvent


def customers_for(organization, params):
    queryset = Customer.objects.filter(organization=organization)
    query = params.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query)
            | Q(email__icontains=query)
            | Q(phone_number__icontains=query)
            | Q(category__icontains=query)
            | Q(tax_identifier__icontains=query)
        )
    category = params.get("category", "").strip()
    if category:
        queryset = queryset.filter(category__iexact=category)
    status = params.get("status", "").strip()
    if status in Customer.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


class CustomerOrganizationMixin(LoginRequiredMixin):
    """Resolve the URL organization through membership and enforce a customer permission."""

    permission_required = "business.customers.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.SME,
        ).first()
        if organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, organization, self.permission_required
        ):
            raise PermissionDenied
        self.organization = organization
        set_active_organization(request, organization)
        return super().dispatch(request, *args, **kwargs)


class CustomerListView(CustomerOrganizationMixin, ListView):
    template_name = "business/customers/list.html"
    context_object_name = "customers"
    paginate_by = 25
    permission_required = "business.customers.view"

    def get_queryset(self):
        return customers_for(self.organization, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_category": self.request.GET.get("category", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "categories": Customer.objects.filter(organization=self.organization)
            .exclude(category="")
            .values_list("category", flat=True)
            .distinct()
            .order_by("category"),
            "can_create_customer": user_has_organization_permission(
                self.request.user, self.organization, "business.customers.create"
            ),
            "can_update_customer": user_has_organization_permission(
                self.request.user, self.organization, "business.customers.update"
            ),
        })
        return context


class CustomerExportView(CustomerOrganizationMixin, View):
    permission_required = "business.customers.view"

    def get(self, request, *args, **kwargs):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="customers-{timezone.localdate().isoformat()}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(["Name", "Type", "Email", "Phone", "Category", "Status", "Created"])
        for customer in customers_for(self.organization, request.GET).iterator():
            writer.writerow([
                self._spreadsheet_safe(customer.name),
                customer.get_customer_type_display(),
                self._spreadsheet_safe(customer.email),
                self._spreadsheet_safe(customer.phone_number),
                self._spreadsheet_safe(customer.category),
                customer.get_status_display(),
                timezone.localtime(customer.created_at).isoformat(),
            ])
        return response

    @staticmethod
    def _spreadsheet_safe(value):
        value = str(value or "")
        formula_probe = value.lstrip(" \t\r\n")
        if value.startswith(("\t", "\r", "\n")) or formula_probe.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value


class CustomerCreateView(CustomerOrganizationMixin, CreateView):
    template_name = "business/customers/form.html"
    form_class = CustomerForm
    permission_required = "business.customers.create"

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.organization = self.organization
            self.object.save()
            CustomerEvent.objects.create(
                organization=self.organization,
                customer=self.object,
                actor=self.request.user,
                action=CustomerEvent.Action.CREATED,
                changed_fields=[],
            )
            record_audit_event(
                organization=self.organization, actor=self.request.user,
                action="business.customer.created", resource_type="business.customer",
                resource_id=self.object.pk, summary="Customer record created",
            )
        messages.success(self.request, "Customer added.")
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def get_success_url(self):
        return reverse(
            "business_customers:detail",
            kwargs={"organization_id": self.organization.pk, "customer_id": self.object.pk},
        )


class CustomerDetailView(CustomerOrganizationMixin, DetailView):
    template_name = "business/customers/detail.html"
    context_object_name = "customer"
    permission_required = "business.customers.view"
    pk_url_kwarg = "customer_id"

    def get_queryset(self):
        return Customer.objects.filter(organization=self.organization)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "history": self.object.history.filter(organization=self.organization)
            .select_related("actor")[:50],
            "can_update_customer": user_has_organization_permission(
                self.request.user, self.organization, "business.customers.update"
            ),
        })
        return context


class CustomerUpdateView(CustomerOrganizationMixin, UpdateView):
    template_name = "business/customers/form.html"
    context_object_name = "customer"
    form_class = CustomerForm
    permission_required = "business.customers.update"
    pk_url_kwarg = "customer_id"

    def get_queryset(self):
        return Customer.objects.filter(organization=self.organization)

    def form_valid(self, form):
        changed_fields = list(form.changed_data)
        with transaction.atomic():
            self.object = form.save()
            if changed_fields:
                CustomerEvent.objects.create(
                    organization=self.organization,
                    customer=self.object,
                    actor=self.request.user,
                    action=CustomerEvent.Action.UPDATED,
                    changed_fields=changed_fields,
                )
                record_audit_event(
                    organization=self.organization, actor=self.request.user,
                    action="business.customer.updated", resource_type="business.customer",
                    resource_id=self.object.pk, summary="Customer record updated",
                    metadata={"changed_fields": changed_fields},
                )
        messages.success(self.request, "Customer updated.")
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def get_success_url(self):
        return reverse(
            "business_customers:detail",
            kwargs={"organization_id": self.organization.pk, "customer_id": self.object.pk},
        )
