from django.urls import path

from . import views

app_name = "impact_gis"

urlpatterns = [
    path("", views.ProgramLocationListView.as_view(), name="list"),
    path("export.geojson", views.ProgramLocationGeoJSONView.as_view(), name="export"),
    path("new/", views.ProgramLocationCreateView.as_view(), name="create"),
    path("<uuid:location_id>/edit/", views.ProgramLocationUpdateView.as_view(), name="update"),
    path("<uuid:location_id>/delete/", views.ProgramLocationDeleteView.as_view(), name="delete"),
]
