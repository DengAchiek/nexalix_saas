from django.urls import path

from . import views

app_name = "subscriptions"

urlpatterns = [
    path(
        "personal-subscription/",
        views.PersonalSubscriptionView.as_view(),
        name="personal",
    ),
    path(
        "personal-subscription/start/",
        views.PersonalSubscriptionStartView.as_view(),
        name="start_personal",
    ),
    path(
        "personal-subscription/portal/",
        views.PersonalBillingPortalView.as_view(),
        name="portal_personal",
    ),
    path("billing/stripe/webhook/", views.stripe_webhook, name="stripe_webhook"),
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
        "organizations/<uuid:organization_id>/subscription/portal/",
        views.OrganizationBillingPortalView.as_view(),
        name="portal",
    ),
    path(
        "organizations/<uuid:organization_id>/subscription/change/",
        views.RequestPlanChangeView.as_view(),
        name="change_request",
    ),
]
