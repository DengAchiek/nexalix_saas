"""Organization creation and creator-scoped settings views."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import ACTIVE_ORGANIZATION_SESSION_KEY, set_active_organization
from apps.memberships.models import OrganizationMembership
from apps.permissions.services import assign_membership_role, ensure_default_roles
from apps.permissions.services import user_has_organization_permission

from .access import managed_organizations_for, organizations_for
from .forms import BranchForm, BusinessProfileForm, OrganizationForm
from .models import Branch, BusinessProfile, Organization


class OrganizationListView(LoginRequiredMixin, ListView):
    template_name = "organizations/list.html"
    context_object_name = "organizations"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if not request.user.is_staff and request.user.account_type not in Organization.Type.values:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = organizations_for(self.request.user).select_related("created_by")
        self.query = self.request.GET.get("q", "").strip()[:100]
        if self.query:
            queryset = queryset.filter(
                Q(name__icontains=self.query)
                | Q(country__icontains=self.query)
                | Q(email__icontains=self.query)
            )
        return queryset.order_by("-updated_at", "name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["query"] = getattr(self, "query", "")
        return context


class OrganizationCreateView(LoginRequiredMixin, CreateView):
    template_name = "organizations/form.html"
    form_class = OrganizationForm

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if not request.user.is_staff and request.user.account_type not in Organization.Type.values:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if not self.request.user.is_staff:
            kwargs["account_type"] = self.request.user.account_type
        return kwargs

    def form_valid(self, form):
        if (
            not self.request.user.is_staff
            and form.cleaned_data["organization_type"] != self.request.user.account_type
        ):
            raise Http404
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.created_by = self.request.user
            self.object.save()
            form.save_m2m()
            record_audit_event(
                organization=self.object, actor=self.request.user,
                action="organization.created", resource_type="organization",
                resource_id=self.object.pk, summary="Organization workspace created",
                metadata={"organization_type": self.object.organization_type}, request=self.request,
            )
            if self.object.organization_type == Organization.Type.SME:
                BusinessProfile.objects.create(organization=self.object)
            roles = ensure_default_roles(self.object)
            membership = OrganizationMembership.objects.create(
                organization=self.object,
                user=self.request.user,
            )
            assign_membership_role(membership, roles["owner"])
            self.request.session[ACTIVE_ORGANIZATION_SESSION_KEY] = str(self.object.pk)
        messages.success(self.request, "Organization created.")
        return redirect("subscriptions:current", organization_id=self.object.pk)

    def get_success_url(self):
        return reverse("organizations:detail", kwargs={"pk": self.object.pk})


class OrganizationDetailView(LoginRequiredMixin, DetailView):
    template_name = "organizations/detail.html"
    context_object_name = "organization"

    def get_queryset(self):
        return organizations_for(self.request.user).select_related("created_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_manage"] = user_has_organization_permission(
            self.request.user, self.object, "platform.organization.update"
        )
        context["can_view_subscription"] = user_has_organization_permission(
            self.request.user, self.object, "platform.subscription.view"
        )
        context["can_view_team"] = user_has_organization_permission(
            self.request.user, self.object, "platform.members.view"
        )
        context["can_view_customers"] = user_has_organization_permission(
            self.request.user, self.object, "business.customers.view"
        )
        context["can_view_finance"] = user_has_organization_permission(
            self.request.user, self.object, "business.finance.view"
        )
        context["can_view_invoicing"] = user_has_organization_permission(
            self.request.user, self.object, "business.invoicing.view"
        )
        context["is_sme"] = self.object.organization_type == Organization.Type.SME
        dashboard_permission = (
            "business.dashboard.view"
            if context["is_sme"]
            else "impact.dashboard.view"
        )
        context["can_open_dashboard"] = user_has_organization_permission(
            self.request.user, self.object, dashboard_permission
        )
        return context


class OrganizationUpdateView(LoginRequiredMixin, UpdateView):
    template_name = "organizations/form.html"
    form_class = OrganizationForm
    context_object_name = "organization"

    def get_queryset(self):
        return managed_organizations_for(self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.request.method == "POST" and self.object:
            self._previous_logo_name = self.object.logo.name if self.object.logo else ""
            self._previous_logo_storage = self.object.logo.storage
        return kwargs

    def form_valid(self, form):
        changed_fields = list(form.changed_data)
        response = super().form_valid(form)
        if changed_fields:
            record_audit_event(
                organization=self.object, actor=self.request.user,
                action="organization.updated", resource_type="organization",
                resource_id=self.object.pk, summary="Organization settings updated",
                metadata={"changed_fields": changed_fields}, request=self.request,
            )
        current_logo_name = self.object.logo.name if self.object.logo else ""
        previous_logo_name = getattr(self, "_previous_logo_name", "")
        if previous_logo_name and previous_logo_name != current_logo_name:
            self._previous_logo_storage.delete(previous_logo_name)
        messages.success(self.request, "Organization details updated.")
        return response

    def get_success_url(self):
        return reverse("organizations:detail", kwargs={"pk": self.object.pk})


class SMEOrganizationPermissionMixin(LoginRequiredMixin):
    """Resolve an SME organization from membership, then enforce its permission."""

    permission_required = "platform.organization.update"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.SME,
        ).first()
        if organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, organization, self.permission_required
        ):
            raise PermissionDenied
        self.organization = organization
        set_active_organization(request, organization)
        return super().dispatch(request, *args, **kwargs)


class BusinessProfileUpdateView(SMEOrganizationPermissionMixin, UpdateView):
    template_name = "business/profile.html"
    form_class = BusinessProfileForm

    def get_object(self, queryset=None):
        profile, _ = BusinessProfile.objects.get_or_create(organization=self.organization)
        return profile

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        context["branches"] = self.object.branches.filter(
            organization=self.organization
        ).order_by("name")
        return context

    def form_valid(self, form):
        messages.success(self.request, "Business profile updated.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("organizations:business_profile", kwargs={"organization_id": self.organization.pk})


class BranchListView(SMEOrganizationPermissionMixin, ListView):
    template_name = "business/branches.html"
    context_object_name = "branches"

    def get_queryset(self):
        profile, _ = BusinessProfile.objects.get_or_create(organization=self.organization)
        return Branch.objects.filter(
            organization=self.organization,
            business_profile=profile,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class BranchFormContextMixin:
    def get_business_profile(self):
        profile, _ = BusinessProfile.objects.get_or_create(organization=self.organization)
        return profile

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({
            "organization": self.organization,
            "business_profile": self.get_business_profile(),
        })
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def get_success_url(self):
        return reverse("organizations:branches", kwargs={"organization_id": self.organization.pk})


class BranchCreateView(SMEOrganizationPermissionMixin, BranchFormContextMixin, CreateView):
    template_name = "business/branch_form.html"
    form_class = BranchForm

    def form_valid(self, form):
        messages.success(self.request, "Branch added.")
        return super().form_valid(form)


class BranchUpdateView(SMEOrganizationPermissionMixin, BranchFormContextMixin, UpdateView):
    template_name = "business/branch_form.html"
    form_class = BranchForm
    context_object_name = "branch"
    pk_url_kwarg = "branch_id"

    def get_queryset(self):
        return Branch.objects.filter(
            organization=self.organization,
            business_profile__organization=self.organization,
        )

    def form_valid(self, form):
        messages.success(self.request, "Branch updated.")
        return super().form_valid(form)
