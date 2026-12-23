from django.contrib import admin

from .models import MobileMoneyPayment, Subscription, SubscriptionHistory, SubscriptionPlan


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = (
        "name", "slug", "sort_order", "monthly_price", "annual_price", "currency_code", "is_active",
    )
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


class SubscriptionHistoryInline(admin.TabularInline):
    model = SubscriptionHistory
    extra = 0
    can_delete = False
    readonly_fields = tuple(field.name for field in SubscriptionHistory._meta.fields)
    fields = ("event_type", "previous_plan", "new_plan", "previous_status", "new_status", "actor", "created_at")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("billing_account", "plan", "status", "billing_cycle", "started_at", "trial_expires_at")
    list_filter = ("status", "billing_cycle")
    search_fields = ("organization__name", "user__email", "plan__name")
    readonly_fields = tuple(field.name for field in Subscription._meta.fields)
    inlines = (SubscriptionHistoryInline,)

    @admin.display(description="Billing account")
    def billing_account(self, obj):
        return obj.organization or obj.user

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SubscriptionHistory)
class SubscriptionHistoryAdmin(admin.ModelAdmin):
    list_display = ("subscription", "event_type", "previous_plan", "new_plan", "actor", "created_at")
    list_filter = ("event_type", "created_at")
    search_fields = ("subscription__organization__name", "subscription__user__email", "actor__email")
    readonly_fields = tuple(field.name for field in SubscriptionHistory._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MobileMoneyPayment)
class MobileMoneyPaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id", "billing_account", "plan", "provider", "country_code", "amount",
        "currency_code", "status", "created_at", "completed_at",
    )
    list_filter = ("provider", "country_code", "status", "created_at")
    search_fields = ("organization__name", "user__email", "provider_reference", "provider_receipt")
    exclude = ("phone_number",)
    readonly_fields = tuple(
        field.name for field in MobileMoneyPayment._meta.fields if field.name != "phone_number"
    )

    @admin.display(description="Billing account")
    def billing_account(self, obj):
        return obj.organization or obj.user

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
