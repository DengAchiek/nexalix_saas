from django.urls import path

from . import views

app_name = "impact_dashboard"

urlpatterns = [
    path("", views.NGODashboardView.as_view(), name="home"),
]
