from django.urls import path

from . import views

app_name = "business_analytics"

urlpatterns = [
    path("", views.BusinessAnalyticsView.as_view(), name="home"),
    path("export.csv", views.BusinessAnalyticsExportView.as_view(), name="export"),
]
