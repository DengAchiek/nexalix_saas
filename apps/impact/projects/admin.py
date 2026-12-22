from django.contrib import admin

from .models import Objective, Project, ProjectMember


class ProjectMemberInline(admin.TabularInline):
    model = ProjectMember
    extra = 0
    autocomplete_fields = ["membership"]


class ObjectiveInline(admin.TabularInline):
    model = Objective
    extra = 0


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "status", "start_date", "end_date", "updated_at")
    list_filter = ("status", "organization")
    search_fields = ("name", "code", "summary", "organization__name")
    readonly_fields = ("created_at", "updated_at")
    inlines = [ProjectMemberInline, ObjectiveInline]


@admin.register(ProjectMember)
class ProjectMemberAdmin(admin.ModelAdmin):
    list_display = ("project", "membership", "organization", "role", "added_at")
    list_filter = ("role", "organization")
    search_fields = ("project__name", "membership__user__email", "organization__name")
    autocomplete_fields = ["project", "membership", "organization"]


@admin.register(Objective)
class ObjectiveAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "organization", "status", "progress_percent", "target_date")
    list_filter = ("status", "organization")
    search_fields = ("title", "project__name", "organization__name")
    autocomplete_fields = ["project", "organization"]
