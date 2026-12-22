from django.urls import path

from . import views

app_name = "impact_grants"

urlpatterns = [
    path("", views.GrantListView.as_view(), name="list"),
    path("new/", views.GrantCreateView.as_view(), name="create"),
    path("donors/", views.DonorListView.as_view(), name="donors"),
    path("donors/new/", views.DonorCreateView.as_view(), name="donor_create"),
    path("donors/<uuid:donor_id>/edit/", views.DonorUpdateView.as_view(), name="donor_update"),
    path("<uuid:grant_id>/", views.GrantDetailView.as_view(), name="detail"),
    path("<uuid:grant_id>/edit/", views.GrantUpdateView.as_view(), name="update"),
    path("<uuid:grant_id>/budgets/new/", views.ProjectBudgetCreateView.as_view(), name="budget_create"),
    path("<uuid:grant_id>/budgets/<uuid:budget_id>/edit/", views.ProjectBudgetUpdateView.as_view(), name="budget_update"),
]
