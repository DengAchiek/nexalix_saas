from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "recipient", "organization", "kind", "title", "read_at")
    list_filter = ("organization", "kind", "read_at", "created_at")
    search_fields = ("recipient__email", "title", "body")
    readonly_fields = ("recipient", "organization", "actor", "kind", "title", "body", "link", "read_at", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_staff and request.method == "GET"

    def has_delete_permission(self, request, obj=None):
        return False
