from django.urls import path

from . import views

app_name = "impact_beneficiaries"

urlpatterns = [
    path("", views.BeneficiaryListView.as_view(), name="list"),
    path("new/", views.BeneficiaryCreateView.as_view(), name="create"),
    path("<uuid:beneficiary_id>/", views.BeneficiaryDetailView.as_view(), name="detail"),
    path("<uuid:beneficiary_id>/edit/", views.BeneficiaryUpdateView.as_view(), name="update"),
    path("<uuid:beneficiary_id>/consent/new/", views.ConsentRecordCreateView.as_view(), name="consent_create"),
    path("<uuid:beneficiary_id>/enrollments/new/", views.ProjectEnrollmentCreateView.as_view(), name="enrollment_create"),
    path("<uuid:beneficiary_id>/enrollments/<uuid:enrollment_id>/edit/", views.ProjectEnrollmentUpdateView.as_view(), name="enrollment_update"),
]
