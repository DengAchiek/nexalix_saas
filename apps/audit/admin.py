from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "organization", "actor", "action", "resource_type", "resource_id", "summary")
    list_filter = ("organization", "action", "resource_type", "created_at")
    search_fields = ("summary", "resource_id", "actor__email")
    readonly_fields = (
        "organization", "actor", "action", "resource_type", "resource_id", "summary",
        "metadata", "remote_address", "user_agent", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_staff and request.method == "GET"

    def has_delete_permission(self, request, obj=None):
        return False
