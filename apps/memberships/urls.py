from django.urls import path

from . import views

app_name = "memberships"

urlpatterns = [
    path("organizations/switch/", views.SwitchOrganizationView.as_view(), name="switch_organization"),
    path(
        "organizations/<uuid:organization_id>/team/",
        views.TeamView.as_view(),
        name="team",
    ),
    path(
        "organizations/<uuid:organization_id>/team/invitations/",
        views.InviteMemberView.as_view(),
        name="invite_member",
    ),
    path(
        "organizations/<uuid:organization_id>/team/members/<uuid:membership_id>/remove/",
        views.RemoveMemberView.as_view(),
        name="remove_member",
    ),
    path(
        "organizations/<uuid:organization_id>/team/invitations/<uuid:invitation_id>/revoke/",
        views.RevokeInvitationView.as_view(),
        name="revoke_invitation",
    ),
    path(
        "organizations/<uuid:organization_id>/team/members/<uuid:membership_id>/role/",
        views.ChangeMemberRoleView.as_view(),
        name="change_member_role",
    ),
    path(
        "invitations/<uuid:invitation_id>/<str:token>/accept/",
        views.AcceptInvitationView.as_view(),
        name="invitation_accept",
    ),
]
