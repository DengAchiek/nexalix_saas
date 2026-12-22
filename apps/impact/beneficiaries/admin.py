from django.contrib import admin

from .models import Beneficiary, ConsentRecord, ProjectEnrollment


class ProjectEnrollmentInline(admin.TabularInline):
    model = ProjectEnrollment
    extra = 0
    autocomplete_fields = ["project"]


@admin.register(Beneficiary)
class BeneficiaryAdmin(admin.ModelAdmin):
    list_display = (
        "display_name", "reference_code", "organization", "beneficiary_type", "status", "locality"
    )
    list_filter = ("beneficiary_type", "age_group", "status", "organization")
    search_fields = ("display_name", "reference_code", "locality", "organization__name")
    inlines = [ProjectEnrollmentInline]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProjectEnrollment)
class ProjectEnrollmentAdmin(admin.ModelAdmin):
    list_display = ("beneficiary", "project", "organization", "status", "enrolled_at")
    list_filter = ("status", "organization")
    search_fields = ("beneficiary__display_name", "project__name", "organization__name")
    autocomplete_fields = ["organization", "beneficiary", "project"]


@admin.register(ConsentRecord)
class ConsentRecordAdmin(admin.ModelAdmin):
    list_display = (
        "beneficiary", "organization", "scope", "action", "method", "effective_at", "recorded_by"
    )
    list_filter = ("scope", "action", "method", "organization")
    search_fields = ("beneficiary__display_name", "beneficiary__reference_code", "organization__name")
    readonly_fields = (
        "organization", "beneficiary", "scope", "action", "method", "effective_at",
        "recorded_by", "previous_record", "note", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
