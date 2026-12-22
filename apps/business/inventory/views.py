"""Tenant-scoped products and safe stock movement entry."""
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ProductCategoryForm, ProductForm, StockMovementForm
from .models import Product, ProductCategory, StockMovement
from .services import products_with_stock, record_stock_movement, stock_on_hand


class InventoryOrganizationMixin(LoginRequiredMixin):
    permission_required = "business.inventory.view"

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
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def product_queryset(self):
        return Product.objects.filter(organization=self.organization)

    def product_url(self, product):
        return reverse(
            "business_inventory:detail",
            kwargs={"organization_id": self.organization.pk, "product_id": product.pk},
        )

    def get_product(self):
        if not hasattr(self, "product"):
            self.product = self.product_queryset().filter(pk=self.kwargs.get("product_id")).first()
            if self.product is None:
                raise Http404
        return self.product


class ProductListView(InventoryOrganizationMixin, ListView):
    template_name = "business/inventory/list.html"
    context_object_name = "products"
    paginate_by = 25

    def get_queryset(self):
        queryset = products_with_stock(self.organization).select_related("category", "preferred_supplier")
        query = self.request.GET.get("q", "").strip()
        category = self.request.GET.get("category", "").strip()
        stock = self.request.GET.get("stock", "").strip()
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(description__icontains=query))
        if category:
            try:
                queryset = queryset.filter(category_id=UUID(category))
            except ValueError:
                queryset = queryset.none()
        if stock == "low":
            queryset = queryset.filter(stock_on_hand__lte=F("reorder_level"))
        elif stock == "out":
            queryset = queryset.filter(stock_on_hand__lte=0)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_category": self.request.GET.get("category", "").strip(),
            "selected_stock": self.request.GET.get("stock", "").strip(),
            "categories": ProductCategory.objects.filter(organization=self.organization),
            "can_create_product": user_has_organization_permission(
                self.request.user, self.organization, "business.inventory.create"
            ),
            "can_update_product": user_has_organization_permission(
                self.request.user, self.organization, "business.inventory.update"
            ),
        })
        return context


class ProductFormMixin(InventoryOrganizationMixin):
    form_class = ProductForm
    template_name = "business/inventory/product_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.save()
        messages.success(self.request, "Product saved.")
        return redirect(self.product_url(self.object))


class ProductCreateView(ProductFormMixin, CreateView):
    permission_required = "business.inventory.create"


class ProductUpdateView(ProductFormMixin, UpdateView):
    permission_required = "business.inventory.update"
    context_object_name = "product"
    pk_url_kwarg = "product_id"

    def get_queryset(self):
        return self.product_queryset()


class ProductDetailView(InventoryOrganizationMixin, DetailView):
    template_name = "business/inventory/detail.html"
    context_object_name = "product"
    pk_url_kwarg = "product_id"

    def get_queryset(self):
        return self.product_queryset().select_related("category", "preferred_supplier")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "stock_on_hand": stock_on_hand(self.object),
            "movements": self.object.movements.filter(organization=self.organization)
            .select_related("actor")[:50],
            "can_update_product": user_has_organization_permission(
                self.request.user, self.organization, "business.inventory.update"
            ),
            "can_create_movement": user_has_organization_permission(
                self.request.user, self.organization, "business.inventory.create"
            ),
        })
        return context


class ProductCategoryCreateView(InventoryOrganizationMixin, CreateView):
    permission_required = "business.inventory.create"
    form_class = ProductCategoryForm
    template_name = "business/inventory/category_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.save()
        messages.success(self.request, "Product category added.")
        return redirect("business_inventory:list", organization_id=self.organization.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class StockMovementCreateView(InventoryOrganizationMixin, CreateView):
    permission_required = "business.inventory.create"
    form_class = StockMovementForm
    template_name = "business/inventory/movement_form.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "product": self.get_product()})
        return context

    def form_valid(self, form):
        product = self.get_product()
        try:
            record_stock_movement(
                organization=self.organization,
                product_id=product.pk,
                kind=form.cleaned_data["kind"],
                quantity=form.cleaned_data["quantity"],
                actor=self.request.user,
                reference=form.cleaned_data["reference"],
                notes=form.cleaned_data["notes"],
            )
        except (ValidationError, Product.DoesNotExist) as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Stock movement recorded.")
        return redirect(self.product_url(product))
