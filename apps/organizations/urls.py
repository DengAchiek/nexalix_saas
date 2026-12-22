from django.urls import path

from . import views

app_name = "organizations"

urlpatterns = [
    path("", views.OrganizationListView.as_view(), name="list"),
    path("new/", views.OrganizationCreateView.as_view(), name="create"),
    path(
        "<uuid:organization_id>/business/",
        views.BusinessProfileUpdateView.as_view(),
        name="business_profile",
    ),
    path(
        "<uuid:organization_id>/business/branches/",
        views.BranchListView.as_view(),
        name="branches",
    ),
    path(
        "<uuid:organization_id>/business/branches/new/",
        views.BranchCreateView.as_view(),
        name="branch_create",
    ),
    path(
        "<uuid:organization_id>/business/branches/<uuid:branch_id>/edit/",
        views.BranchUpdateView.as_view(),
        name="branch_update",
    ),
    path("<uuid:pk>/", views.OrganizationDetailView.as_view(), name="detail"),
    path("<uuid:pk>/edit/", views.OrganizationUpdateView.as_view(), name="update"),
]
