from django.contrib import admin

from .models import MembershipRole, OrganizationInvitation, OrganizationMembership


@admin.register(OrganizationMembership)
class OrganizationMembershipAdmin(admin.ModelAdmin):
    list_display = ["organization", "user", "status", "joined_at"]
    list_filter = ["status", "organization__organization_type"]
    search_fields = ["organization__name", "user__email"]
    readonly_fields = ["id", "joined_at", "updated_at"]


@admin.register(OrganizationInvitation)
class OrganizationInvitationAdmin(admin.ModelAdmin):
    list_display = ["organization", "email", "invited_by", "created_at", "expires_at", "accepted_at", "revoked_at"]
    list_filter = ["created_at", "expires_at", "accepted_at", "revoked_at"]
    search_fields = ["organization__name", "email", "invited_by__email"]
    readonly_fields = ["id", "token_hash", "created_at", "expires_at", "accepted_at", "revoked_at"]


@admin.register(MembershipRole)
class MembershipRoleAdmin(admin.ModelAdmin):
    list_display = ["membership", "role", "assigned_by", "assigned_at"]
    list_filter = ["role__key", "role__organization"]
    search_fields = ["membership__user__email", "membership__organization__name", "role__name"]
    readonly_fields = ["id", "assigned_at"]
