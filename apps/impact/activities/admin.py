from django.contrib import admin

from .models import Activity


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = (
        "title", "project", "organization", "status", "priority", "assigned_to", "due_date"
    )
    list_filter = ("status", "priority", "organization")
    search_fields = (
        "title", "description", "project__name", "organization__name", "assigned_to__user__email"
    )
    autocomplete_fields = ["project", "organization", "assigned_to", "created_by"]
