"""Tenant-scoped beneficiary registry and append-only consent records."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import BeneficiaryForm, ConsentRecordForm, ProjectEnrollmentForm
from .models import Beneficiary, ConsentRecord, ProjectEnrollment


class BeneficiaryOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.beneficiaries.view"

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

    def beneficiary_queryset(self):
        return Beneficiary.objects.filter(organization=self.organization)

    def beneficiary_url(self, beneficiary):
        return reverse(
            "impact_beneficiaries:detail",
            kwargs={"organization_id": self.organization.pk, "beneficiary_id": beneficiary.pk},
        )

    def get_beneficiary(self):
        if not hasattr(self, "beneficiary"):
            self.beneficiary = self.beneficiary_queryset().filter(
                pk=self.kwargs.get("beneficiary_id")
            ).first()
            if self.beneficiary is None:
                raise Http404
        return self.beneficiary


class BeneficiaryListView(BeneficiaryOrganizationMixin, ListView):
    template_name = "impact/beneficiaries/list.html"
    context_object_name = "beneficiaries"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.beneficiary_queryset()
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        beneficiary_type = self.request.GET.get("type", "").strip()
        if query:
            queryset = queryset.filter(
                Q(display_name__icontains=query)
                | Q(reference_code__icontains=query)
                | Q(locality__icontains=query)
            )
        if status in Beneficiary.Status.values:
            queryset = queryset.filter(status=status)
        if beneficiary_type in Beneficiary.Type.values:
            queryset = queryset.filter(beneficiary_type=beneficiary_type)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "selected_type": self.request.GET.get("type", "").strip(),
            "status_choices": Beneficiary.Status.choices,
            "type_choices": Beneficiary.Type.choices,
            "can_create_beneficiary": user_has_organization_permission(
                self.request.user, self.organization, "impact.beneficiaries.create"
            ),
        })
        return context


class BeneficiaryFormMixin(BeneficiaryOrganizationMixin):
    form_class = BeneficiaryForm
    template_name = "impact/beneficiaries/form.html"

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
            action="impact.beneficiary.created" if creating else "impact.beneficiary.updated",
            resource_type="impact.beneficiary", resource_id=self.object.pk,
            summary="Beneficiary record created" if creating else "Beneficiary record updated",
            metadata={"status": self.object.status},
        )
        messages.success(self.request, "Beneficiary record saved.")
        return redirect(self.beneficiary_url(self.object))


class BeneficiaryCreateView(BeneficiaryFormMixin, CreateView):
    permission_required = "impact.beneficiaries.create"


class BeneficiaryUpdateView(BeneficiaryFormMixin, UpdateView):
    permission_required = "impact.beneficiaries.update"
    context_object_name = "beneficiary"
    pk_url_kwarg = "beneficiary_id"

    def get_queryset(self):
        return self.beneficiary_queryset()


class BeneficiaryDetailView(BeneficiaryOrganizationMixin, DetailView):
    permission_required = "impact.beneficiaries.view"
    template_name = "impact/beneficiaries/detail.html"
    context_object_name = "beneficiary"
    pk_url_kwarg = "beneficiary_id"

    def get_queryset(self):
        return self.beneficiary_queryset()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        records = list(self.object.consents.select_related("recorded_by").all())
        latest_by_scope = {}
        for record in records:
            latest_by_scope.setdefault(record.scope, record)
        scope_states = [
            {
                "value": value,
                "label": label,
                "record": latest_by_scope.get(value),
                "is_current": bool(
                    latest_by_scope.get(value)
                    and latest_by_scope[value].action == ConsentRecord.Action.GRANTED
                ),
            }
            for value, label in ConsentRecord.Scope.choices
        ]
        context.update({
            "organization": self.organization,
            "scope_states": scope_states,
            "consent_history": records,
            "enrollments": self.object.enrollments.select_related("project"),
            "can_update_beneficiary": user_has_organization_permission(
                self.request.user, self.organization, "impact.beneficiaries.update"
            ),
            "can_manage_consent": user_has_organization_permission(
                self.request.user, self.organization, "impact.beneficiaries.update"
            ),
        })
        return context


class ProjectEnrollmentCreateView(BeneficiaryOrganizationMixin, CreateView):
    permission_required = "impact.beneficiaries.update"
    form_class = ProjectEnrollmentForm
    template_name = "impact/beneficiaries/enrollment_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "beneficiary": self.get_beneficiary()})
        return kwargs

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.beneficiary = self.get_beneficiary()
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.enrollment.created", resource_type="impact.enrollment",
            resource_id=self.object.pk, summary="Beneficiary enrolled in a project",
            metadata={"project_id": self.object.project_id, "status": self.object.status},
        )
        messages.success(self.request, "Beneficiary enrolled in the project.")
        return redirect(self.beneficiary_url(self.object.beneficiary))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "beneficiary": self.get_beneficiary()})
        return context


class ProjectEnrollmentUpdateView(BeneficiaryOrganizationMixin, UpdateView):
    permission_required = "impact.beneficiaries.update"
    form_class = ProjectEnrollmentForm
    template_name = "impact/beneficiaries/enrollment_form.html"
    context_object_name = "enrollment"
    pk_url_kwarg = "enrollment_id"

    def get_queryset(self):
        return ProjectEnrollment.objects.filter(
            organization=self.organization, beneficiary_id=self.kwargs.get("beneficiary_id")
        ).select_related("beneficiary", "project")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "beneficiary": self.get_beneficiary()})
        return kwargs

    def form_valid(self, form):
        self.object = form.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.enrollment.updated", resource_type="impact.enrollment",
            resource_id=self.object.pk, summary="Project enrollment updated",
            metadata={"project_id": self.object.project_id, "status": self.object.status},
        )
        messages.success(self.request, "Project enrollment updated.")
        return redirect(self.beneficiary_url(self.get_beneficiary()))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "beneficiary": self.get_beneficiary()})
        return context


class ConsentRecordCreateView(BeneficiaryOrganizationMixin, CreateView):
    permission_required = "impact.beneficiaries.update"
    form_class = ConsentRecordForm
    template_name = "impact/beneficiaries/consent_form.html"

    def form_valid(self, form):
        beneficiary = self.get_beneficiary()
        scope = form.cleaned_data["scope"]
        previous = beneficiary.consents.filter(scope=scope).order_by("-effective_at", "-created_at").first()
        action = form.cleaned_data["action"]
        if action == ConsentRecord.Action.WITHDRAWN and (
            previous is None or previous.action != ConsentRecord.Action.GRANTED
        ):
            form.add_error("action", "There is no current consent for this scope to withdraw.")
            return self.form_invalid(form)
        if action == ConsentRecord.Action.GRANTED and previous and previous.action == ConsentRecord.Action.GRANTED:
            form.add_error("action", "Consent is already current for this scope.")
            return self.form_invalid(form)
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.beneficiary = beneficiary
        self.object.recorded_by = self.request.user
        self.object.previous_record = previous
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action=f"impact.consent.{self.object.action}", resource_type="impact.consent",
            resource_id=self.object.pk, summary="Beneficiary consent history updated",
            metadata={"scope": self.object.scope},
        )
        messages.success(self.request, "Consent history updated.")
        return redirect(self.beneficiary_url(beneficiary))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "beneficiary": self.get_beneficiary()})
        return context
