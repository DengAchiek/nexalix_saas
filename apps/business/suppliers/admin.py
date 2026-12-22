from django.contrib import admin

from .models import PurchaseOrder, PurchaseOrderItem, PurchaseOrderSequence, Supplier, SupplierEvent


class SupplierEventInline(admin.TabularInline):
    model = SupplierEvent
    extra = 0
    can_delete = False
    readonly_fields = ("organization", "supplier", "actor", "action", "changed_fields", "created_at")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "category", "email", "status", "updated_at")
    list_filter = ("status", "supplier_type", "organization")
    search_fields = ("name", "email", "phone_number", "category", "organization__name")
    readonly_fields = ("created_at", "updated_at")
    inlines = [SupplierEventInline]


@admin.register(SupplierEvent)
class SupplierEventAdmin(admin.ModelAdmin):
    list_display = ("supplier", "organization", "action", "actor", "created_at")
    list_filter = ("action", "organization")
    search_fields = ("supplier__name", "organization__name", "actor__email")
    readonly_fields = ("organization", "supplier", "actor", "action", "changed_fields", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PurchaseOrderItemInline(admin.TabularInline):
    model = PurchaseOrderItem
    extra = 0
    readonly_fields = ("quantity_received",)


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "supplier", "organization", "status", "order_date", "currency_code")
    list_filter = ("status", "organization", "currency_code")
    search_fields = ("order_number", "supplier__name", "organization__name")
    readonly_fields = ("order_number", "created_by", "ordered_at", "created_at", "updated_at")
    inlines = [PurchaseOrderItemInline]


@admin.register(PurchaseOrderSequence)
class PurchaseOrderSequenceAdmin(admin.ModelAdmin):
    list_display = ("organization", "next_number")
    readonly_fields = ("organization", "next_number")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
