from django.contrib import admin

from .models import Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "project", "period_start", "period_end", "generated_at")
    list_filter = ("organization", "project")
    search_fields = ("title", "project__name", "organization__name")
    readonly_fields = (
        "organization", "project", "title", "period_start", "period_end", "snapshot",
        "created_by", "generated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff
