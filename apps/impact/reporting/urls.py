from django.urls import path

from . import views

app_name = "impact_reporting"

urlpatterns = [
    path("", views.ReportListView.as_view(), name="list"),
    path("new/", views.ReportCreateView.as_view(), name="create"),
    path("<uuid:report_id>/", views.ReportDetailView.as_view(), name="detail"),
    path("<uuid:report_id>/export.csv", views.ReportCsvView.as_view(), name="csv"),
    path("<uuid:report_id>/export.pdf", views.ReportPdfView.as_view(), name="pdf"),
]
