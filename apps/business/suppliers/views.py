"""Tenant-scoped supplier directory, history, and filtered export."""
import csv

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, DecimalField, F, Max, Q, Sum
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

from .forms import SupplierForm
from .models import PurchaseOrder, PurchaseOrderItem, Supplier, SupplierEvent
from .purchase_forms import PurchaseOrderForm, PurchaseOrderItemForm, PurchaseReceiptForm
from .services import cancel_purchase_order, create_purchase_order, issue_purchase_order, receive_purchase_order_item


def suppliers_for(organization, params):
    queryset = Supplier.objects.filter(organization=organization)
    query = params.get("q", "").strip()
    category = params.get("category", "").strip()
    status = params.get("status", "").strip()
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query) | Q(email__icontains=query) | Q(phone_number__icontains=query)
            | Q(category__icontains=query) | Q(tax_identifier__icontains=query)
        )
    if category:
        queryset = queryset.filter(category__iexact=category)
    if status in Supplier.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


class SupplierOrganizationMixin(LoginRequiredMixin):
    permission_required = "business.suppliers.view"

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
            request.user, self.organization, self.permission_required
        ):
            raise PermissionDenied
        extra_permission = getattr(self, "extra_permission_required", None)
        if extra_permission and not user_has_organization_permission(
            request.user, self.organization, extra_permission
        ):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def supplier_url(self, supplier):
        return reverse(
            "business_suppliers:detail",
            kwargs={"organization_id": self.organization.pk, "supplier_id": supplier.pk},
        )


class SupplierListView(SupplierOrganizationMixin, ListView):
    template_name = "business/suppliers/list.html"
    context_object_name = "suppliers"
    paginate_by = 25

    def get_queryset(self):
        return suppliers_for(self.organization, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_category": self.request.GET.get("category", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "categories": Supplier.objects.filter(organization=self.organization)
            .exclude(category="").values_list("category", flat=True).distinct().order_by("category"),
            "can_create_supplier": user_has_organization_permission(
                self.request.user, self.organization, "business.suppliers.create"
            ),
            "can_update_supplier": user_has_organization_permission(
                self.request.user, self.organization, "business.suppliers.update"
            ),
        })
        return context


class SupplierExportView(SupplierOrganizationMixin, View):
    def get(self, request, *args, **kwargs):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="suppliers-{timezone.localdate().isoformat()}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(["Name", "Type", "Email", "Phone", "Category", "Tax identifier", "Status", "Updated"])
        for supplier in suppliers_for(self.organization, request.GET).iterator():
            writer.writerow([
                self._safe(supplier.name), supplier.get_supplier_type_display(),
                self._safe(supplier.email), self._safe(supplier.phone_number),
                self._safe(supplier.category), self._safe(supplier.tax_identifier),
                supplier.get_status_display(), timezone.localtime(supplier.updated_at).isoformat(),
            ])
        return response

    @staticmethod
    def _safe(value):
        value = str(value or "")
        probe = value.lstrip(" \t\r\n")
        if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
            return "'" + value
        return value


class SupplierCreateView(SupplierOrganizationMixin, CreateView):
    permission_required = "business.suppliers.create"
    template_name = "business/suppliers/form.html"
    form_class = SupplierForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.organization = self.organization
            self.object.save()
            SupplierEvent.objects.create(
                organization=self.organization, supplier=self.object, actor=self.request.user,
                action=SupplierEvent.Action.CREATED, changed_fields=[],
            )
            record_audit_event(
                organization=self.organization, actor=self.request.user,
                action="suppliers.supplier.created", resource_type="suppliers.supplier",
                resource_id=self.object.pk, summary="Supplier record created",
            )
        messages.success(self.request, "Supplier added.")
        return redirect(self.supplier_url(self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class SupplierDetailView(SupplierOrganizationMixin, DetailView):
    template_name = "business/suppliers/detail.html"
    context_object_name = "supplier"
    pk_url_kwarg = "supplier_id"

    def get_queryset(self):
        return Supplier.objects.filter(organization=self.organization)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "history": self.object.history.filter(organization=self.organization).select_related("actor")[:50],
            "purchase_orders": self.object.purchase_orders.filter(
                organization=self.organization
            ).annotate(
                computed_total=Sum(
                    F("items__quantity") * F("items__unit_cost"),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                )
            ).order_by("-created_at")[:10],
            "can_update_supplier": user_has_organization_permission(
                self.request.user, self.organization, "business.suppliers.update"
            ),
        })
        return context


class SupplierUpdateView(SupplierOrganizationMixin, UpdateView):
    permission_required = "business.suppliers.update"
    template_name = "business/suppliers/form.html"
    context_object_name = "supplier"
    form_class = SupplierForm
    pk_url_kwarg = "supplier_id"

    def get_queryset(self):
        return Supplier.objects.filter(organization=self.organization)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        changed_fields = list(form.changed_data)
        with transaction.atomic():
            self.object = form.save()
            if changed_fields:
                SupplierEvent.objects.create(
                    organization=self.organization, supplier=self.object, actor=self.request.user,
                    action=SupplierEvent.Action.UPDATED, changed_fields=changed_fields,
                )
                record_audit_event(
                    organization=self.organization, actor=self.request.user,
                    action="suppliers.supplier.updated", resource_type="suppliers.supplier",
                    resource_id=self.object.pk, summary="Supplier record updated",
                    metadata={"changed_fields": changed_fields},
                )
        messages.success(self.request, "Supplier updated.")
        return redirect(self.supplier_url(self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class PurchaseOrderOrganizationMixin(SupplierOrganizationMixin):
    extra_permission_required = None

    def order_queryset(self):
        return PurchaseOrder.objects.filter(organization=self.organization).select_related("supplier")

    def order_url(self, order):
        return reverse(
            "business_suppliers:purchase_order_detail",
            kwargs={"organization_id": self.organization.pk, "order_id": order.pk},
        )

    def get_order(self):
        if not hasattr(self, "order"):
            self.order = self.order_queryset().filter(pk=self.kwargs.get("order_id")).first()
            if self.order is None:
                raise Http404
        return self.order


class PurchaseOrderListView(PurchaseOrderOrganizationMixin, ListView):
    template_name = "business/suppliers/purchase_order_list.html"
    context_object_name = "purchase_orders"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.order_queryset()
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        if query:
            queryset = queryset.filter(
                Q(order_number__icontains=query) | Q(supplier__name__icontains=query)
            )
        if status in PurchaseOrder.Status.values:
            queryset = queryset.filter(status=status)
        return queryset.annotate(
            item_count=Count("items"),
            computed_total=Sum(
                F("items__quantity") * F("items__unit_cost"),
                output_field=DecimalField(max_digits=18, decimal_places=2),
            ),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "status_choices": PurchaseOrder.Status.choices,
            "can_create_order": user_has_organization_permission(
                self.request.user, self.organization, "business.suppliers.create"
            ),
        })
        return context


class PurchaseOrderFormMixin(PurchaseOrderOrganizationMixin):
    form_class = PurchaseOrderForm
    template_name = "business/suppliers/purchase_order_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class PurchaseOrderCreateView(PurchaseOrderFormMixin, CreateView):
    permission_required = "business.suppliers.create"

    def form_valid(self, form):
        try:
            self.object = create_purchase_order(self.organization, form.cleaned_data, self.request.user)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Draft purchase order {self.object.order_number} created.")
        return redirect(self.order_url(self.object))


class PurchaseOrderUpdateView(PurchaseOrderFormMixin, UpdateView):
    permission_required = "business.suppliers.update"
    context_object_name = "order"
    pk_url_kwarg = "order_id"

    def get_queryset(self):
        return self.order_queryset().filter(status=PurchaseOrder.Status.DRAFT)

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.save()
        messages.success(self.request, "Draft purchase order updated.")
        return redirect(self.order_url(self.object))


class PurchaseOrderDetailView(PurchaseOrderOrganizationMixin, DetailView):
    template_name = "business/suppliers/purchase_order_detail.html"
    context_object_name = "order"
    pk_url_kwarg = "order_id"

    def get_queryset(self):
        return self.order_queryset().annotate(
            computed_total=Sum(
                F("items__quantity") * F("items__unit_cost"),
                output_field=DecimalField(max_digits=18, decimal_places=2),
            )
        ).prefetch_related("items__product")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        can_update = user_has_organization_permission(
            self.request.user, self.organization, "business.suppliers.update"
        )
        context.update({
            "organization": self.organization,
            "items": self.object.items.select_related("product"),
            "can_update_order": can_update,
            "can_edit_order": can_update and self.object.status == PurchaseOrder.Status.DRAFT,
            "can_issue_order": can_update and self.object.status == PurchaseOrder.Status.DRAFT and self.object.items.exists(),
            "can_cancel_order": can_update and self.object.status in {
                PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED,
            },
            "can_receive_order": can_update and self.object.status in {
                PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL,
            } and user_has_organization_permission(
                self.request.user, self.organization, "business.inventory.create"
            ),
        })
        return context


class PurchaseOrderItemCreateView(PurchaseOrderOrganizationMixin, CreateView):
    permission_required = "business.suppliers.update"
    form_class = PurchaseOrderItemForm
    template_name = "business/suppliers/purchase_order_item_form.html"

    def get_form_kwargs(self):
        order = self.get_order()
        if order.status != PurchaseOrder.Status.DRAFT:
            raise PermissionDenied
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "purchase_order": order})
        return kwargs

    def form_valid(self, form):
        order = self.get_order()
        if self.get_order().status != PurchaseOrder.Status.DRAFT:
            raise PermissionDenied
        self.object = form.save(commit=False)
        self.object.purchase_order = order
        if not self.object.description:
            self.object.description = self.object.product.name
        self.object.position = (order.items.aggregate(maximum=Max("position"))["maximum"] or 0) + 1
        self.object.save()
        messages.success(self.request, "Purchase order item added.")
        return redirect(self.order_url(order))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "order": self.get_order()})
        return context


class PurchaseOrderItemUpdateView(PurchaseOrderOrganizationMixin, UpdateView):
    permission_required = "business.suppliers.update"
    form_class = PurchaseOrderItemForm
    template_name = "business/suppliers/purchase_order_item_form.html"
    context_object_name = "item"
    pk_url_kwarg = "item_id"

    def get_queryset(self):
        return PurchaseOrderItem.objects.filter(
            purchase_order_id=self.kwargs.get("order_id"),
            purchase_order__organization=self.organization,
            purchase_order__status=PurchaseOrder.Status.DRAFT,
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "purchase_order": self.get_order()})
        return kwargs

    def form_valid(self, form):
        self.object = form.save()
        messages.success(self.request, "Purchase order item updated.")
        return redirect(self.order_url(self.get_order()))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "order": self.get_order()})
        return context


class PurchaseOrderIssueView(PurchaseOrderOrganizationMixin, View):
    permission_required = "business.suppliers.update"

    def post(self, request, *args, **kwargs):
        try:
            order = issue_purchase_order(self.organization, self.kwargs.get("order_id"), request.user)
        except PurchaseOrder.DoesNotExist:
            raise Http404
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect("business_suppliers:purchase_order_detail", organization_id=self.organization.pk, order_id=kwargs.get("order_id"))
        messages.success(request, f"Purchase order {order.order_number} issued.")
        return redirect(self.order_url(order))


class PurchaseOrderCancelView(PurchaseOrderOrganizationMixin, View):
    permission_required = "business.suppliers.update"

    def post(self, request, *args, **kwargs):
        try:
            order = cancel_purchase_order(self.organization, self.kwargs.get("order_id"), request.user)
        except PurchaseOrder.DoesNotExist:
            raise Http404
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect("business_suppliers:purchase_order_detail", organization_id=self.organization.pk, order_id=kwargs.get("order_id"))
        messages.success(request, "Purchase order cancelled.")
        return redirect(self.order_url(order))


class PurchaseOrderReceiveView(PurchaseOrderOrganizationMixin, CreateView):
    permission_required = "business.suppliers.update"
    extra_permission_required = "business.inventory.create"
    form_class = PurchaseReceiptForm
    template_name = "business/suppliers/purchase_receipt_form.html"

    def get_item(self):
        if not hasattr(self, "item"):
            self.item = PurchaseOrderItem.objects.filter(
                purchase_order_id=self.kwargs.get("order_id"),
                purchase_order__organization=self.organization,
                pk=self.kwargs.get("item_id"),
            ).select_related("product", "purchase_order").first()
            if self.item is None:
                raise Http404
            if self.item.purchase_order.status not in {
                PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL,
            }:
                raise PermissionDenied
        return self.item

    def form_valid(self, form):
        item = self.get_item()
        try:
            order = receive_purchase_order_item(
                organization=self.organization,
                purchase_order_id=item.purchase_order_id,
                item_id=item.pk,
                quantity=form.cleaned_data["quantity"],
                actor=self.request.user,
            )
        except (PurchaseOrder.DoesNotExist, PurchaseOrderItem.DoesNotExist):
            raise Http404
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Receipt recorded and inventory stock updated.")
        return redirect(self.order_url(order))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item = self.get_item()
        context.update({"organization": self.organization, "order": item.purchase_order, "item": item})
        return context
