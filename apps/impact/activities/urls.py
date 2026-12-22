from django.urls import path

from . import views

app_name = "impact_activities"

urlpatterns = [
    path("", views.ActivityListView.as_view(), name="list"),
    path("new/", views.ActivityCreateView.as_view(), name="create"),
    path("<uuid:activity_id>/", views.ActivityDetailView.as_view(), name="detail"),
    path("<uuid:activity_id>/edit/", views.ActivityUpdateView.as_view(), name="update"),
    path("<uuid:activity_id>/delete/", views.ActivityDeleteView.as_view(), name="delete"),
]
