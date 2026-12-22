from django.urls import path

from . import views

app_name = "subscriptions"

urlpatterns = [
    path(
        "organizations/<uuid:organization_id>/subscription/",
        views.CurrentSubscriptionView.as_view(),
        name="current",
    ),
    path(
        "organizations/<uuid:organization_id>/subscription/start/",
        views.StartSubscriptionView.as_view(),
        name="start",
    ),
    path(
        "organizations/<uuid:organization_id>/subscription/change/",
        views.RequestPlanChangeView.as_view(),
        name="change_request",
    ),
]
