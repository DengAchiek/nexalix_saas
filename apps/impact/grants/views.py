"""Tenant-scoped donor, grant, and project budget workflows."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import DonorForm, GrantForm, ProjectBudgetForm
from .models import Donor, Grant, ProjectBudget


class GrantOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.grants.view"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.organization = organizations_for(request.user).filter(
            pk=kwargs.get("organization_id"),
            status=Organization.Status.ACTIVE,
            organization_type=Organization.Type.NGO,
        ).first()
        if self.organization is None:
            raise Http404
        if not user_has_organization_permission(
            request.user, self.organization, self.permission_required
        ):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def grant_queryset(self):
        return Grant.objects.filter(organization=self.organization)

    def donor_queryset(self):
        return Donor.objects.filter(organization=self.organization)

    def grant_url(self, grant):
        return reverse(
            "impact_grants:grant_detail",
            kwargs={"organization_id": self.organization.pk, "grant_id": grant.pk},
        )


class DonorListView(GrantOrganizationMixin, ListView):
    template_name = "impact/grants/donor_list.html"
    context_object_name = "donors"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.donor_queryset().annotate(grant_count=Count("grants"))
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(contact_name__icontains=query))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "can_manage_grants": user_has_organization_permission(
                self.request.user, self.organization, "impact.grants.update"
            ),
            "can_create_donor": user_has_organization_permission(
                self.request.user, self.organization, "impact.grants.create"
            ),
        })
        return context


class DonorFormMixin(GrantOrganizationMixin):
    form_class = DonorForm
    template_name = "impact/grants/donor_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        creating = self.object._state.adding
        self.object.organization = self.organization
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.donor.created" if creating else "impact.donor.updated",
            resource_type="impact.donor", resource_id=self.object.pk,
            summary="Donor record created" if creating else "Donor record updated",
        )
        messages.success(self.request, "Donor saved.")
        return redirect("impact_grants:donors", organization_id=self.organization.pk)


class DonorCreateView(DonorFormMixin, CreateView):
    permission_required = "impact.grants.create"


class DonorUpdateView(DonorFormMixin, UpdateView):
    permission_required = "impact.grants.update"
    context_object_name = "donor"
    pk_url_kwarg = "donor_id"

    def get_queryset(self):
        return self.donor_queryset()


class GrantListView(GrantOrganizationMixin, ListView):
    template_name = "impact/grants/list.html"
    context_object_name = "grants"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.grant_queryset().select_related("donor")
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        if query:
            queryset = queryset.filter(
                Q(title__icontains=query)
                | Q(reference_code__icontains=query)
                | Q(donor__name__icontains=query)
            )
        if status in Grant.Status.values:
            queryset = queryset.filter(status=status)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "status_choices": Grant.Status.choices,
            "can_create_grant": user_has_organization_permission(
                self.request.user, self.organization, "impact.grants.create"
            ),
        })
        return context


class GrantFormMixin(GrantOrganizationMixin):
    form_class = GrantForm
    template_name = "impact/grants/form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        creating = self.object._state.adding
        self.object.organization = self.organization
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.grant.created" if creating else "impact.grant.updated",
            resource_type="impact.grant", resource_id=self.object.pk,
            summary="Grant record created" if creating else "Grant record updated",
            metadata={"status": self.object.status, "currency": self.object.currency},
        )
        messages.success(self.request, "Grant saved.")
        return redirect(self.grant_url(self.object))


class GrantCreateView(GrantFormMixin, CreateView):
    permission_required = "impact.grants.create"


class GrantUpdateView(GrantFormMixin, UpdateView):
    permission_required = "impact.grants.update"
    context_object_name = "grant"
    pk_url_kwarg = "grant_id"

    def get_queryset(self):
        return self.grant_queryset()


class GrantDetailView(GrantOrganizationMixin, DetailView):
    permission_required = "impact.grants.view"
    template_name = "impact/grants/detail.html"
    context_object_name = "grant"
    pk_url_kwarg = "grant_id"

    def get_queryset(self):
        return self.grant_queryset().select_related("donor")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        budgets = self.object.budgets.select_related("project")
        context.update({
            "organization": self.organization,
            "budgets": budgets,
            "allocated_total": budgets.aggregate(total=Sum("allocated_amount"))["total"] or 0,
            "spent_total": budgets.aggregate(total=Sum("spent_amount"))["total"] or 0,
            "can_update_grant": user_has_organization_permission(
                self.request.user, self.organization, "impact.grants.update"
            ),
        })
        return context


class ProjectBudgetFormMixin(GrantOrganizationMixin):
    form_class = ProjectBudgetForm
    template_name = "impact/grants/budget_form.html"

    def get_grant(self):
        if not hasattr(self, "grant"):
            self.grant = self.grant_queryset().filter(pk=self.kwargs.get("grant_id")).first()
            if self.grant is None:
                raise Http404
        return self.grant

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "grant": self.get_grant()})
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "grant": self.get_grant()})
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        creating = self.object._state.adding
        self.object.organization = self.organization
        self.object.grant = self.get_grant()
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.budget.created" if creating else "impact.budget.updated",
            resource_type="impact.project_budget", resource_id=self.object.pk,
            summary="Project budget allocation created" if creating else "Project budget allocation updated",
            metadata={"grant_id": self.object.grant_id, "allocated_amount": self.object.allocated_amount},
        )
        messages.success(self.request, "Project budget allocation saved.")
        return redirect(self.grant_url(self.object.grant))


class ProjectBudgetCreateView(ProjectBudgetFormMixin, CreateView):
    permission_required = "impact.grants.update"


class ProjectBudgetUpdateView(ProjectBudgetFormMixin, UpdateView):
    permission_required = "impact.grants.update"
    context_object_name = "budget"
    pk_url_kwarg = "budget_id"

    def get_queryset(self):
        return ProjectBudget.objects.filter(
            organization=self.organization, grant_id=self.kwargs.get("grant_id")
        )
