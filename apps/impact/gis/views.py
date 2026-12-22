"""Role-checked programme locations and organization GeoJSON export."""
import json
from decimal import Decimal
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.audit.services import record_audit_event
from apps.core.tenant import set_active_organization
from apps.impact.projects.models import Project
from apps.organizations.access import organizations_for
from apps.organizations.models import Organization
from apps.permissions.services import user_has_organization_permission

from .forms import ProgramLocationForm
from .models import ProgramLocation


def locations_for(organization, params):
    queryset = ProgramLocation.objects.filter(organization=organization).select_related("project", "created_by")
    query = params.get("q", "").strip()
    project_id = params.get("project", "").strip()
    status = params.get("status", "").strip()
    if query:
        queryset = queryset.filter(name__icontains=query) | queryset.filter(description__icontains=query)
        # Narrow the union back to this tenant explicitly for safe, consistent export behavior.
        queryset = queryset.filter(organization=organization).select_related("project", "created_by")
    if project_id:
        try:
            project_id = UUID(project_id)
        except ValueError:
            return queryset.none()
        queryset = queryset.filter(project_id=project_id)
    if status == "active":
        queryset = queryset.filter(is_active=True)
    elif status == "inactive":
        queryset = queryset.filter(is_active=False)
    return queryset.order_by("name")


class LocationOrganizationMixin(LoginRequiredMixin):
    permission_required = "impact.gis.view"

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
        if not user_has_organization_permission(request.user, self.organization, self.permission_required):
            raise PermissionDenied
        set_active_organization(request, self.organization)
        return super().dispatch(request, *args, **kwargs)

    def location_url(self):
        return reverse("impact_gis:list", kwargs={"organization_id": self.organization.pk})

    def location_queryset(self):
        return ProgramLocation.objects.filter(organization=self.organization).select_related("project", "created_by")


class ProgramLocationListView(LocationOrganizationMixin, ListView):
    template_name = "impact/gis/list.html"
    context_object_name = "locations"

    def get_queryset(self):
        return locations_for(self.organization, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        locations = list(context["locations"])
        for location in locations:
            location.map_x = float((location.longitude + Decimal("180")) * Decimal("1000") / Decimal("360"))
            location.map_y = float((Decimal("90") - location.latitude) * Decimal("500") / Decimal("180"))
        context.update({
            "locations": locations,
            "organization": self.organization,
            "query": self.request.GET.get("q", "").strip(),
            "selected_project": self.request.GET.get("project", "").strip(),
            "selected_status": self.request.GET.get("status", "").strip(),
            "projects": Project.objects.filter(organization=self.organization).order_by("name"),
            "can_create_location": user_has_organization_permission(
                self.request.user, self.organization, "impact.gis.create"
            ),
            "can_update_location": user_has_organization_permission(
                self.request.user, self.organization, "impact.gis.update"
            ),
            "can_delete_location": user_has_organization_permission(
                self.request.user, self.organization, "impact.gis.delete"
            ),
        })
        return context


class ProgramLocationCreateView(LocationOrganizationMixin, CreateView):
    permission_required = "impact.gis.create"
    template_name = "impact/gis/form.html"
    form_class = ProgramLocationForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.organization = self.organization
        self.object.created_by = self.request.user
        self.object.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.location.created", resource_type="impact.location",
            resource_id=self.object.pk, summary="Programme location created",
            metadata={"location_type": self.object.location_type},
        )
        messages.success(self.request, "Programme location added.")
        return redirect(self.location_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ProgramLocationUpdateView(LocationOrganizationMixin, UpdateView):
    permission_required = "impact.gis.update"
    template_name = "impact/gis/form.html"
    form_class = ProgramLocationForm
    context_object_name = "location"
    pk_url_kwarg = "location_id"

    def get_queryset(self):
        return self.location_queryset()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        self.object = form.save()
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.location.updated", resource_type="impact.location",
            resource_id=self.object.pk, summary="Programme location updated",
            metadata={"location_type": self.object.location_type},
        )
        messages.success(self.request, "Programme location updated.")
        return redirect(self.location_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ProgramLocationDeleteView(LocationOrganizationMixin, DeleteView):
    permission_required = "impact.gis.delete"
    template_name = "impact/gis/confirm_delete.html"
    pk_url_kwarg = "location_id"

    def get_queryset(self):
        return self.location_queryset()

    def get_success_url(self):
        return self.location_url()

    def form_valid(self, form):
        location_id = self.object.pk
        messages.success(self.request, "Programme location removed.")
        response = super().form_valid(form)
        record_audit_event(
            organization=self.organization, actor=self.request.user,
            action="impact.location.deleted", resource_type="impact.location",
            resource_id=location_id, summary="Programme location removed",
        )
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class ProgramLocationGeoJSONView(LocationOrganizationMixin, View):
    def get(self, request, *args, **kwargs):
        features = []
        for location in locations_for(self.organization, request.GET).iterator():
            features.append({
                "type": "Feature",
                "id": str(location.pk),
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(location.longitude), float(location.latitude)],
                },
                "properties": {
                    "name": location.name,
                    "location_type": location.location_type,
                    "project": location.project.name if location.project_id else None,
                    "description": location.description,
                    "active": location.is_active,
                },
            })
        payload = {"type": "FeatureCollection", "features": features}
        response = HttpResponse(
            json.dumps(payload, ensure_ascii=False), content_type="application/geo+json; charset=utf-8"
        )
        response["Content-Disposition"] = "attachment; filename=programme-locations.geojson"
        return response
