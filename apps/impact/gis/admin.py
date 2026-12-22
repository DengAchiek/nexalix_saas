from django.contrib import admin

from .models import ProgramLocation


@admin.register(ProgramLocation)
class ProgramLocationAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "project", "location_type", "latitude", "longitude", "is_active")
    list_filter = ("location_type", "is_active", "organization")
    search_fields = ("name", "description", "project__name", "organization__name")
    autocomplete_fields = ["project", "organization"]
    readonly_fields = ("created_by", "created_at", "updated_at")
