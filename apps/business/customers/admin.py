from django.contrib import admin

from .models import Customer, CustomerEvent


class CustomerEventInline(admin.TabularInline):
    model = CustomerEvent
    extra = 0
    can_delete = False
    readonly_fields = tuple(field.name for field in CustomerEvent._meta.fields)
    fields = ("action", "actor", "changed_fields", "created_at")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "customer_type", "organization", "email", "category", "status")
    list_filter = ("customer_type", "status", "category", "country")
    search_fields = ("name", "email", "phone_number", "tax_identifier", "organization__name")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (CustomerEventInline,)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj:
            fields.append("organization")
        return fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        CustomerEvent.objects.create(
            organization=obj.organization,
            customer=obj,
            actor=request.user,
            action=CustomerEvent.Action.UPDATED if change else CustomerEvent.Action.CREATED,
            changed_fields=list(form.changed_data) if change else [],
        )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CustomerEvent)
class CustomerEventAdmin(admin.ModelAdmin):
    list_display = ("customer", "organization", "action", "actor", "created_at")
    list_filter = ("action", "created_at")
    search_fields = ("customer__name", "organization__name", "actor__email")
    readonly_fields = tuple(field.name for field in CustomerEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
