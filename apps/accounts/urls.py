from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("verification-sent/", views.VerificationSentView.as_view(), name="verification_sent"),
    path("resend-verification/", views.ResendVerificationView.as_view(), name="resend_verification"),
    path("verify/<uidb64>/<token>/", views.VerifyEmailView.as_view(), name="verify_email"),
    path("password-reset/", views.PasswordResetView.as_view(), name="password_reset"),
    path("password-reset/done/", views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path(
        "password-reset/confirm/<uidb64>/<token>/",
        views.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("password-reset/complete/", views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("password-change/", views.PasswordChangeView.as_view(), name="password_change"),
    path("password-change/done/", views.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("profile/", views.ProfileUpdateView.as_view(), name="profile"),
    path("workspace/", views.WorkspaceView.as_view(), name="workspace"),
    path("personal-workspace/", views.PersonalWorkspaceView.as_view(), name="personal_workspace"),
    path(
        "dashboard/<uuid:organization_id>/",
        views.OrganizationDashboardRedirectView.as_view(),
        name="organization_dashboard",
    ),
    path("platform/", views.PlatformDashboardView.as_view(), name="platform_dashboard"),
]
