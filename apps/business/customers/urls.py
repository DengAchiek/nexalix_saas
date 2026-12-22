from django.urls import path

from . import views

app_name = "business_customers"

urlpatterns = [
    path("", views.CustomerListView.as_view(), name="list"),
    path("export.csv", views.CustomerExportView.as_view(), name="export"),
    path("new/", views.CustomerCreateView.as_view(), name="create"),
    path("<uuid:customer_id>/", views.CustomerDetailView.as_view(), name="detail"),
    path("<uuid:customer_id>/edit/", views.CustomerUpdateView.as_view(), name="update"),
]
