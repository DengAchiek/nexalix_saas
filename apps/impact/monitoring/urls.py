from django.urls import path

from . import views

app_name = "impact_monitoring"

urlpatterns = [
    path("", views.IndicatorListView.as_view(), name="indicator_list"),
    path("indicators/new/", views.IndicatorCreateView.as_view(), name="indicator_create"),
    path("indicators/<uuid:indicator_id>/", views.IndicatorDetailView.as_view(), name="indicator_detail"),
    path("indicators/<uuid:indicator_id>/edit/", views.IndicatorUpdateView.as_view(), name="indicator_update"),
    path("indicators/<uuid:indicator_id>/delete/", views.IndicatorDeleteView.as_view(), name="indicator_delete"),
    path("indicators/<uuid:indicator_id>/periods/new/", views.IndicatorPeriodCreateView.as_view(), name="period_create"),
    path("periods/<uuid:period_id>/", views.IndicatorPeriodDetailView.as_view(), name="period_detail"),
    path("periods/<uuid:period_id>/submit/", views.DataSubmissionCreateView.as_view(), name="submission_create"),
    path("periods/<uuid:period_id>/submissions/<uuid:submission_id>/review/", views.DataSubmissionReviewView.as_view(), name="submission_review"),
]
