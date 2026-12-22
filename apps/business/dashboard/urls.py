from django.urls import path

from . import views

app_name = "business_dashboard"

urlpatterns = [
    path("", views.SMEDashboardView.as_view(), name="home"),
]
