from django.contrib import admin

from apps.memberships.models import OrganizationMembership
from apps.permissions.services import assign_membership_role, ensure_default_roles

from .models import Branch, BusinessProfile, Organization


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["name", "organization_type", "status", "created_by", "created_at"]
    list_filter = ["organization_type", "status", "country"]
    search_fields = ["name", "email", "registration_details", "created_by__email"]
    readonly_fields = ["id", "created_by", "created_at", "updated_at"]

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj:
            fields.append("organization_type")
        return fields

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        if obj.organization_type == Organization.Type.SME:
            BusinessProfile.objects.get_or_create(organization=obj)
        if not change:
            roles = ensure_default_roles(obj)
            membership, _ = OrganizationMembership.objects.get_or_create(
                organization=obj,
                user=request.user,
            )
            assign_membership_role(membership, roles["owner"], assigned_by=request.user)


@admin.register(BusinessProfile)
class BusinessProfileAdmin(admin.ModelAdmin):
    list_display = ["organization", "trading_name", "industry", "currency_code"]
    search_fields = ["organization__name", "trading_name", "tax_identifier"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "organization", "is_headquarters", "status"]
    list_filter = ["status", "is_headquarters", "country"]
    search_fields = ["name", "code", "organization__name", "city"]
    readonly_fields = ["id", "created_at", "updated_at"]
