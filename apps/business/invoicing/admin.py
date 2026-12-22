from django.contrib import admin

from .models import Invoice, InvoiceItem, InvoiceSequence, Payment


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0
    can_delete = False
    readonly_fields = tuple(field.name for field in InvoiceItem._meta.fields)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "customer_name", "organization", "status", "currency_code", "total_amount", "due_date")
    list_filter = ("status", "currency_code", "due_date")
    search_fields = ("invoice_number", "customer_name", "customer_email", "organization__name")
    readonly_fields = tuple(field.name for field in Invoice._meta.fields)
    inlines = (InvoiceItemInline,)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice", "payment_date", "amount", "currency_code", "method", "organization")
    list_filter = ("method", "currency_code", "payment_date")
    search_fields = ("invoice__invoice_number", "reference", "organization__name")
    readonly_fields = tuple(field.name for field in Payment._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(InvoiceSequence)
class InvoiceSequenceAdmin(admin.ModelAdmin):
    list_display = ("organization", "next_number")
    readonly_fields = ("organization", "next_number")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
