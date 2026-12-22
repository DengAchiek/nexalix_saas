from django.contrib import admin

from .models import DataSubmission, Indicator, IndicatorPeriod, IndicatorResult


class IndicatorPeriodInline(admin.TabularInline):
    model = IndicatorPeriod
    extra = 0


@admin.register(Indicator)
class IndicatorAdmin(admin.ModelAdmin):
    list_display = (
        "name", "organization", "objective", "baseline_value", "target_value", "frequency", "is_active"
    )
    list_filter = ("direction", "frequency", "is_active", "organization")
    search_fields = ("name", "objective__title", "objective__project__name", "organization__name")
    autocomplete_fields = ["organization", "objective"]
    inlines = [IndicatorPeriodInline]


@admin.register(IndicatorPeriod)
class IndicatorPeriodAdmin(admin.ModelAdmin):
    list_display = ("indicator", "organization", "period_start", "period_end", "target_value", "due_date")
    list_filter = ("organization", "indicator__frequency")
    search_fields = ("indicator__name", "organization__name")
    autocomplete_fields = ["organization", "indicator"]


@admin.register(DataSubmission)
class DataSubmissionAdmin(admin.ModelAdmin):
    list_display = ("period", "organization", "reported_value", "status", "submitted_by", "submitted_at")
    list_filter = ("status", "organization")
    search_fields = ("period__indicator__name", "submitted_by__email", "organization__name")
    readonly_fields = ("submitted_at",)
    autocomplete_fields = ["organization", "period", "submitted_by", "reviewed_by"]


@admin.register(IndicatorResult)
class IndicatorResultAdmin(admin.ModelAdmin):
    list_display = ("period", "organization", "value", "approved_by", "approved_at")
    list_filter = ("organization",)
    search_fields = ("period__indicator__name", "organization__name")
    readonly_fields = ("approved_at",)
    autocomplete_fields = ["organization", "period", "submission", "approved_by"]
