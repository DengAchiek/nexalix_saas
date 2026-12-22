from django.contrib import admin

from .models import Expense, ExpenseCategory, Transaction


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "organization__name")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


class ExpenseInline(admin.StackedInline):
    model = Expense
    extra = 0
    can_delete = False
    readonly_fields = tuple(field.name for field in Expense._meta.fields)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("transaction_date", "kind", "amount", "currency_code", "organization", "created_by")
    list_filter = ("kind", "currency_code", "transaction_date")
    search_fields = ("description", "reference", "organization__name")
    readonly_fields = tuple(field.name for field in Transaction._meta.fields)
    inlines = (ExpenseInline,)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("transaction", "organization", "category", "payee_name")
    list_filter = ("category",)
    search_fields = ("transaction__description", "category__name", "organization__name", "payee_name")
    readonly_fields = tuple(field.name for field in Expense._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
