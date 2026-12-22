"""Tenant-scoped NGO project, membership, and objective workflows."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ObjectiveForm, ProjectForm, ProjectMemberForm
from .models import Objective, Project, ProjectMember


class ProjectOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.projects.view"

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

    def project_queryset(self):
        return Project.objects.filter(organization=self.organization)

    def project_url(self, project):
        return reverse(
            "impact_projects:detail",
            kwargs={"organization_id": self.organization.pk, "project_id": project.pk},
        )


class ProjectObjectMixin(ProjectOrganizationMixin):
    def get_project(self):
        if not hasattr(self, "project"):
            self.project = self.project_queryset().filter(pk=self.kwargs.get("project_id")).first()
            if self.project is None:
                raise Http404
        return self.project

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        can_view_activities = user_has_organization_permission(
            self.request.user, self.organization, "impact.activities.view"
        )
        context.update({
            "organization": self.organization,
            "project": self.get_project(),
            "can_update_project": user_has_organization_permission(
                self.request.user, self.organization, "impact.projects.update"
            ),
            "can_delete_project": user_has_organization_permission(
                self.request.user, self.organization, "impact.projects.delete"
            ),
        })
        return context


class ProjectListView(ProjectOrganizationMixin, ListView):
    template_name = "impact/projects/list.html"
    context_object_name = "projects"
    paginate_by = 20

    def get_queryset(self):
        queryset = self.project_queryset().prefetch_related("members", "objectives")
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        if query:
            queryset = queryset.filter(
                Q(name__icontains=query) | Q(code__icontains=query) | Q(summary__icontains=query)
            )
        if status in Project.Status.values:
            queryset = queryset.filter(status=status)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "status_choices": Project.Status.choices,
            "can_create_project": user_has_organization_permission(
                self.request.user, self.organization, "impact.projects.create"
            ),
        })
        return context


class ProjectCreateView(ProjectOrganizationMixin, CreateView):
    permission_required = "impact.projects.create"
    form_class = ProjectForm
    template_name = "impact/projects/form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save(commit=False)
            self.object.organization = self.organization
            self.object.created_by = self.request.user
            self.object.save()
            record_audit_event(
                organization=self.organization, actor=self.request.user,
                action="impact.project.created", resource_type="impact.project",
                resource_id=self.object.pk, summary="Project created",
            )
        messages.success(self.request, "Project created.")
        return redirect(self.project_url(self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ProjectDetailView(ProjectObjectMixin, DetailView):
    permission_required = "impact.projects.view"
    template_name = "impact/projects/detail.html"
    context_object_name = "project"
    pk_url_kwarg = "project_id"

    def get_queryset(self):
        return self.project_queryset().prefetch_related(
            "members__membership__user", "objectives"
        )

    def get_project(self):
        return self.object

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "project": self.object,
            "can_update_project": user_has_organization_permission(
                self.request.user, self.organization, "impact.projects.update"
            ),
            "can_delete_project": user_has_organization_permission(
                self.request.user, self.organization, "impact.projects.delete"
            ),
            "objectives": self.object.objectives.all(),
            "members": self.object.members.select_related("membership__user"),
            "activities": self.object.activities.select_related("assigned_to__user")[:10]
            if can_view_activities else [],
            "can_view_activities": can_view_activities,
            "can_create_activity": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.create"
            ),
            "can_update_activities": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.update"
            ),
        })
        return context


class ProjectUpdateView(ProjectObjectMixin, UpdateView):
    permission_required = "impact.projects.update"
    form_class = ProjectForm
    template_name = "impact/projects/form.html"
    context_object_name = "project"
    pk_url_kwarg = "project_id"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_queryset(self):
        return self.project_queryset()

    def form_valid(self, form):
        self.object = form.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.project.updated", resource_type="impact.project",
            resource_id=self.object.pk, summary="Project updated",
            metadata={"status": self.object.status},
        )
        messages.success(self.request, "Project updated.")
        return redirect(self.project_url(self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "project": self.object})
        return context


class ProjectDeleteView(ProjectObjectMixin, View):
    permission_required = "impact.projects.delete"
    template_name = "impact/projects/confirm_delete.html"

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {
            "organization": self.organization,
            "project": self.get_project(),
        })

    def post(self, request, *args, **kwargs):
        project = self.get_project()
        project_id = project.pk
        project.delete()
        record_audit_event(
            organization=self.organization, actor=request.user,
            action="impact.project.deleted", resource_type="impact.project",
            resource_id=project_id, summary="Project deleted",
        )
        messages.success(request, "Project deleted.")
        return redirect("impact_projects:list", organization_id=self.organization.pk)


class ProjectMemberCreateView(ProjectObjectMixin, CreateView):
    permission_required = "impact.projects.update"
    form_class = ProjectMemberForm
    template_name = "impact/projects/member_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"organization": self.organization, "project": self.get_project()})
        return kwargs

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.project = self.get_project()
        self.object.organization = self.organization
        self.object.save()
        messages.success(self.request, "Project team member added.")
        return redirect(self.project_url(self.object.project))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "project": self.get_project()})
        return context


class ProjectMemberRemoveView(ProjectObjectMixin, View):
    permission_required = "impact.projects.update"

    def post(self, request, *args, **kwargs):
        project = self.get_project()
        member = ProjectMember.objects.filter(
            organization=self.organization,
            project=project,
            pk=self.kwargs.get("member_id"),
        ).first()
        if member is None:
            raise Http404
        member.delete()
        messages.success(request, "Project team member removed.")
        return redirect(self.project_url(project))


class ObjectiveFormView(ProjectObjectMixin):
    permission_required = "impact.projects.update"
    form_class = ObjectiveForm
    template_name = "impact/projects/objective_form.html"

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.project = self.get_project()
        self.object.organization = self.organization
        self.object.save()
        messages.success(self.request, "Project objective saved.")
        return redirect(self.project_url(self.object.project))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organization": self.organization, "project": self.get_project()})
        return context


class ObjectiveCreateView(ObjectiveFormView, CreateView):
    pass


class ObjectiveUpdateView(ObjectiveFormView, UpdateView):
    pk_url_kwarg = "objective_id"
    context_object_name = "objective"

    def get_queryset(self):
        return Objective.objects.filter(
            organization=self.organization, project=self.get_project()
        )


class ObjectiveDeleteView(ProjectObjectMixin, View):
    permission_required = "impact.projects.update"

    def post(self, request, *args, **kwargs):
        project = self.get_project()
        objective = Objective.objects.filter(
            organization=self.organization,
            project=project,
            pk=self.kwargs.get("objective_id"),
        ).first()
        if objective is None:
            raise Http404
        objective.delete()
        messages.success(request, "Project objective removed.")
        return redirect(self.project_url(project))
