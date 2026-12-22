from django.contrib import admin

from .models import Product, ProductCategory, StockMovement


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "created_at")
    list_filter = ("organization",)
    search_fields = ("name", "organization__name")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "sku", "organization", "category", "preferred_supplier", "is_active")
    list_filter = ("is_active", "category", "organization")
    search_fields = ("name", "sku", "organization__name", "preferred_supplier__name")
    autocomplete_fields = ["organization", "category", "preferred_supplier"]


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("product", "organization", "kind", "quantity", "actor", "created_at")
    list_filter = ("kind", "organization")
    search_fields = ("product__name", "product__sku", "reference", "organization__name")
    readonly_fields = ("organization", "product", "kind", "quantity", "reference", "notes", "actor", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
