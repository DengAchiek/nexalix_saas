from django.contrib import admin

from .models import ContactInquiry


@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "workspace_type", "organization_name", "status", "created_at")
    list_filter = ("status", "workspace_type", "created_at")
    search_fields = ("name", "email", "organization_name", "message")
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ()
