from django.urls import path

from . import views

app_name = "impact_projects"

urlpatterns = [
    path("", views.ProjectListView.as_view(), name="list"),
    path("new/", views.ProjectCreateView.as_view(), name="create"),
    path("<uuid:project_id>/", views.ProjectDetailView.as_view(), name="detail"),
    path("<uuid:project_id>/edit/", views.ProjectUpdateView.as_view(), name="update"),
    path("<uuid:project_id>/delete/", views.ProjectDeleteView.as_view(), name="delete"),
    path("<uuid:project_id>/members/new/", views.ProjectMemberCreateView.as_view(), name="member_add"),
    path("<uuid:project_id>/members/<uuid:member_id>/remove/", views.ProjectMemberRemoveView.as_view(), name="member_remove"),
    path("<uuid:project_id>/objectives/new/", views.ObjectiveCreateView.as_view(), name="objective_add"),
    path("<uuid:project_id>/objectives/<uuid:objective_id>/edit/", views.ObjectiveUpdateView.as_view(), name="objective_update"),
    path("<uuid:project_id>/objectives/<uuid:objective_id>/remove/", views.ObjectiveDeleteView.as_view(), name="objective_remove"),
]
