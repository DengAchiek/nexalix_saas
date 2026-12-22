from django.contrib import admin

from .models import Permission, Role, RolePermission


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ["code", "product", "module", "action"]
    list_filter = ["product", "module", "action"]
    search_fields = ["code", "description"]
    readonly_fields = ["code", "product", "module", "action", "description"]


class RolePermissionInline(admin.TabularInline):
    model = RolePermission
    extra = 0
    autocomplete_fields = ["permission"]


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ["name", "key", "organization", "is_system", "updated_at"]
    list_filter = ["key", "is_system", "organization__organization_type"]
    search_fields = ["name", "key", "organization__name"]
    readonly_fields = ["id", "created_at", "updated_at"]
    inlines = [RolePermissionInline]
