from django.contrib import admin

from .models import Donor, Grant, ProjectBudget


class ProjectBudgetInline(admin.TabularInline):
    model = ProjectBudget
    extra = 0
    autocomplete_fields = ["project"]


@admin.register(Donor)
class DonorAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "donor_type", "email", "is_active")
    list_filter = ("donor_type", "is_active", "organization")
    search_fields = ("name", "contact_name", "email", "organization__name")


@admin.register(Grant)
class GrantAdmin(admin.ModelAdmin):
    list_display = (
        "title", "donor", "organization", "status", "requested_amount", "awarded_amount", "currency"
    )
    list_filter = ("status", "currency", "organization")
    search_fields = ("title", "reference_code", "donor__name", "organization__name")
    autocomplete_fields = ["organization", "donor"]
    inlines = [ProjectBudgetInline]


@admin.register(ProjectBudget)
class ProjectBudgetAdmin(admin.ModelAdmin):
    list_display = ("grant", "project", "organization", "category", "allocated_amount", "spent_amount")
    list_filter = ("organization",)
    search_fields = ("grant__title", "project__name", "category", "organization__name")
    autocomplete_fields = ["organization", "grant", "project"]
