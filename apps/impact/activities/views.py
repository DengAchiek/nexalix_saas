"""Tenant-scoped activity planning and progress tracking."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.notifications.services import notify_user
from uuid import UUID

from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ActivityForm
from .models import Activity


class ActivityOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.activities.view"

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

    def activity_queryset(self):
        return Activity.objects.filter(organization=self.organization)

    def activity_url(self, activity):
        return reverse(
            "impact_activities:detail",
            kwargs={"organization_id": self.organization.pk, "activity_id": activity.pk},
        )


class ActivityListView(ActivityOrganizationMixin, ListView):
    template_name = "impact/activities/list.html"
    context_object_name = "activities"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.activity_queryset().select_related("project", "assigned_to__user")
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        priority = self.request.GET.get("priority", "").strip()
        project_id = self.request.GET.get("project", "").strip()
        if query:
            queryset = queryset.filter(
                Q(title__icontains=query)
                | Q(description__icontains=query)
                | Q(project__name__icontains=query)
                | Q(assigned_to__user__email__icontains=query)
            )
        if status in Activity.Status.values:
            queryset = queryset.filter(status=status)
        if priority in Activity.Priority.values:
            queryset = queryset.filter(priority=priority)
        if project_id:
            try:
                queryset = queryset.filter(project_id=UUID(project_id))
            except ValueError:
                queryset = queryset.none()
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "selected_priority": self.request.GET.get("priority", "").strip(),
            "selected_project": self.request.GET.get("project", "").strip(),
            "status_choices": Activity.Status.choices,
            "priority_choices": Activity.Priority.choices,
            "projects": self.organization.impact_projects.order_by("name"),
            "can_create_activity": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.create"
            ),
            "can_update_activity": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.update"
            ),
        })
        return context


class ActivityFormMixin(ActivityOrganizationMixin):
    form_class = ActivityForm
    template_name = "impact/activities/form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context

    def form_valid(self, form):
        old_assignee_id = getattr(self.object, "assigned_to_id", None) if getattr(self, "object", None) else None
        self.object = form.save(commit=False)
        creating = self.object._state.adding
        self.object.organization = self.organization
        if self.object._state.adding:
            self.object.created_by = self.request.user
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.activity.created" if creating else "impact.activity.updated",
            resource_type="impact.activity", resource_id=self.object.pk,
            summary="Programme activity created" if creating else "Programme activity updated",
            metadata={"status": self.object.status},
        )
        if self.object.assigned_to_id and self.object.assigned_to_id != old_assignee_id:
            assignee = self.object.assigned_to.user
            if assignee.pk != self.request.user.pk:
                notify_user(
                    recipient=assignee, organization=self.organization, actor=self.request.user,
                    kind="impact.activity.assigned", title="A programme activity was assigned to you",
                    body="Open the activity to review its project, status, and due date.",
                    link=self.activity_url(self.object),
                )
        messages.success(self.request, "Activity saved.")
        return redirect(self.activity_url(self.object))


class ActivityCreateView(ActivityFormMixin, CreateView):
    permission_required = "impact.activities.create"

    def get_initial(self):
        initial = super().get_initial()
        project_id = self.request.GET.get("project", "").strip()
        if project_id:
            try:
                project = self.organization.impact_projects.filter(pk=UUID(project_id)).first()
            except ValueError:
                project = None
            if project is not None:
                initial["project"] = project
        return initial


class ActivityDetailView(ActivityOrganizationMixin, DetailView):
    permission_required = "impact.activities.view"
    template_name = "impact/activities/detail.html"
    context_object_name = "activity"
    pk_url_kwarg = "activity_id"

    def get_queryset(self):
        return self.activity_queryset().select_related("project", "assigned_to__user", "created_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "organization": self.organization,
            "can_update_activity": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.update"
            ),
            "can_delete_activity": user_has_organization_permission(
                self.request.user, self.organization, "impact.activities.delete"
            ),
        })
        return context


class ActivityUpdateView(ActivityFormMixin, UpdateView):
    permission_required = "impact.activities.update"
    context_object_name = "activity"
    pk_url_kwarg = "activity_id"

    def get_queryset(self):
        return self.activity_queryset()


class ActivityDeleteView(ActivityOrganizationMixin, View):
    permission_required = "impact.activities.delete"

    def get(self, request, *args, **kwargs):
        activity = self.activity_queryset().filter(pk=self.kwargs.get("activity_id")).first()
        if activity is None:
            raise Http404
        return render(request, "impact/activities/confirm_delete.html", {
            "organization": self.organization,
            "activity": activity,
        })

    def post(self, request, *args, **kwargs):
        activity = self.activity_queryset().filter(pk=self.kwargs.get("activity_id")).first()
        if activity is None:
            raise Http404
        activity.delete()
        messages.success(request, "Activity deleted.")
        return redirect("impact_activities:list", organization_id=self.organization.pk)
