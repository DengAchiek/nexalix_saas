import re
from datetime import timedelta
from urllib.parse import urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.tenant import ACTIVE_ORGANIZATION_SESSION_KEY
from apps.memberships.models import OrganizationInvitation, OrganizationMembership
from apps.permissions.services import assign_membership_role, ensure_default_roles
from apps.organizations.models import Organization

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class MembershipFlowTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.invited_user = User.objects.create_user(email="member@example.com", password=PASSWORD)
        self.other_user = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.organization = Organization.objects.create(
            created_by=self.owner,
            name="Bright Future Initiative",
            organization_type=Organization.Type.NGO,
        )
        self.roles = ensure_default_roles(self.organization)
        self.owner_membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.owner,
        )
        assign_membership_role(self.owner_membership, self.roles["owner"])
        self.client.force_login(self.owner)
        self.team_url = reverse(
            "memberships:team",
            kwargs={"organization_id": self.organization.pk},
        )
        self.invite_url = reverse(
            "memberships:invite_member",
            kwargs={"organization_id": self.organization.pk},
        )

    def send_invitation(self, email="member@example.com"):
        return self.client.post(
            self.invite_url,
            {"email": email, "role": self.roles["staff"].pk},
        )

    def invite_path_and_token(self):
        link = re.search(r"http://testserver\S+", mail.outbox[-1].body).group(0)
        parsed = urlparse(link)
        path_parts = parsed.path.strip("/").split("/")
        return parsed.path, path_parts[-2]

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_owner_invites_user_and_invitee_accepts_with_matching_account(self):
        response = self.send_invitation(" MEMBER@example.com ")

        self.assertRedirects(response, self.team_url)
        invitation = OrganizationInvitation.objects.get(organization=self.organization)
        self.assertEqual(invitation.email, "member@example.com")
        self.assertEqual(len(mail.outbox), 1)
        accept_path, raw_token = self.invite_path_and_token()
        self.assertNotEqual(invitation.token_hash, raw_token)
        self.assertEqual(len(invitation.token_hash), 64)

        self.client.force_login(self.invited_user)
        self.assertEqual(self.client.get(accept_path).status_code, 200)
        invitation.refresh_from_db()
        self.assertIsNone(invitation.accepted_at)

        response = self.client.post(accept_path)
        self.assertRedirects(
            response,
            reverse("organizations:detail", kwargs={"pk": self.organization.pk}),
        )
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.accepted_at)
        membership = OrganizationMembership.objects.get(
            organization=self.organization,
            user=self.invited_user,
        )
        self.assertEqual(membership.status, OrganizationMembership.Status.ACTIVE)
        self.assertEqual(
            self.client.session[ACTIVE_ORGANIZATION_SESSION_KEY],
            str(self.organization.pk),
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_invitation_cannot_be_accepted_by_another_account(self):
        self.send_invitation()
        accept_path, _ = self.invite_path_and_token()
        self.client.force_login(self.other_user)

        self.assertEqual(self.client.get(accept_path).status_code, 403)
        self.assertFalse(
            OrganizationMembership.objects.filter(
                organization=self.organization,
                user=self.other_user,
            ).exists()
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_expired_invitation_is_rejected(self):
        self.send_invitation()
        accept_path, _ = self.invite_path_and_token()
        invitation = OrganizationInvitation.objects.get(organization=self.organization)
        invitation.expires_at = timezone.now() - timedelta(seconds=1)
        invitation.save(update_fields=["expires_at"])
        self.client.force_login(self.invited_user)

        self.assertEqual(self.client.get(accept_path).status_code, 400)
        self.assertFalse(
            OrganizationMembership.objects.filter(
                organization=self.organization,
                user=self.invited_user,
            ).exists()
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_owner_can_revoke_invitation_and_only_owner_can_invite(self):
        self.send_invitation()
        invitation = OrganizationInvitation.objects.get(organization=self.organization)
        revoke_url = reverse(
            "memberships:revoke_invitation",
            kwargs={
                "organization_id": self.organization.pk,
                "invitation_id": invitation.pk,
            },
        )
        self.assertRedirects(self.client.post(revoke_url), self.team_url)
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.revoked_at)

        self.client.force_login(self.invited_user)
        self.assertEqual(self.client.get(self.team_url).status_code, 404)
        self.assertEqual(self.client.post(self.invite_url, {"email": "new@example.com"}).status_code, 404)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_owner_can_remove_member_and_removed_member_loses_access(self):
        self.send_invitation()
        accept_path, _ = self.invite_path_and_token()
        self.client.force_login(self.invited_user)
        self.client.post(accept_path)
        membership = OrganizationMembership.objects.get(
            organization=self.organization,
            user=self.invited_user,
        )

        self.client.force_login(self.owner)
        remove_url = reverse(
            "memberships:remove_member",
            kwargs={
                "organization_id": self.organization.pk,
                "membership_id": membership.pk,
            },
        )
        self.assertRedirects(self.client.post(remove_url), self.team_url)
        membership.refresh_from_db()
        self.assertEqual(membership.status, OrganizationMembership.Status.REMOVED)

        self.client.force_login(self.invited_user)
        detail_url = reverse("organizations:detail", kwargs={"pk": self.organization.pk})
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        switch_url = reverse("memberships:switch_organization")
        self.assertEqual(
            self.client.post(switch_url, {"organization_id": self.organization.pk}).status_code,
            404,
        )

    def test_switch_only_accepts_accessible_active_organizations_and_safe_next_url(self):
        second = Organization.objects.create(
            created_by=self.owner,
            name="Second Organization",
            organization_type=Organization.Type.SME,
        )
        OrganizationMembership.objects.create(organization=second, user=self.owner)
        switch_url = reverse("memberships:switch_organization")
        response = self.client.post(
            switch_url,
            {
                "organization_id": second.pk,
                "next": "https://example.invalid/redirect",
            },
        )
        self.assertRedirects(response, reverse("accounts:workspace"))
        self.assertEqual(
            self.client.session[ACTIVE_ORGANIZATION_SESSION_KEY],
            str(second.pk),
        )
        workspace = self.client.get(reverse("accounts:workspace"))
        self.assertEqual(workspace.context["active_organization"], second)

        self.client.force_login(self.other_user)
        self.assertEqual(
            self.client.post(switch_url, {"organization_id": second.pk}).status_code,
            404,
        )

    def test_member_can_view_team_but_cannot_change_organization_settings(self):
        membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.invited_user,
        )
        assign_membership_role(membership, self.roles["viewer"])
        self.client.force_login(self.invited_user)

        self.assertEqual(self.client.get(self.team_url).status_code, 200)
        update_url = reverse("organizations:update", kwargs={"pk": self.organization.pk})
        self.assertEqual(self.client.get(update_url).status_code, 404)

    def test_creator_cannot_remove_owner_membership(self):
        remove_url = reverse(
            "memberships:remove_member",
            kwargs={
                "organization_id": self.organization.pk,
                "membership_id": self.owner_membership.pk,
            },
        )
        self.assertEqual(self.client.post(remove_url).status_code, 404)

    def test_owner_can_change_role_and_viewer_is_read_only(self):
        membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.invited_user,
        )
        assign_membership_role(membership, self.roles["staff"])
        change_url = reverse(
            "memberships:change_member_role",
            kwargs={
                "organization_id": self.organization.pk,
                "membership_id": membership.pk,
            },
        )
        response = self.client.post(change_url, {"role": self.roles["viewer"].pk})
        self.assertRedirects(response, self.team_url)

        from apps.permissions.services import membership_has_permission

        membership.refresh_from_db()
        self.assertTrue(membership_has_permission(membership, "business.finance.view"))
        self.assertFalse(membership_has_permission(membership, "business.finance.update"))
        self.assertFalse(membership_has_permission(membership, "impact.beneficiaries.view"))

    def test_administrator_manages_settings_and_team_while_manager_has_operational_access(self):
        from apps.permissions.services import membership_has_permission

        admin_membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=self.invited_user,
        )
        assign_membership_role(admin_membership, self.roles["administrator"])
        self.client.force_login(self.invited_user)
        update_url = reverse("organizations:update", kwargs={"pk": self.organization.pk})
        self.assertEqual(self.client.get(update_url).status_code, 200)
        self.assertEqual(self.client.get(self.team_url).status_code, 200)

        manager_user = User.objects.create_user(
            email="manager@example.com", password=PASSWORD
        )
        manager_membership = OrganizationMembership.objects.create(
            organization=self.organization,
            user=manager_user,
        )
        assign_membership_role(manager_membership, self.roles["manager"])
        self.assertTrue(
            membership_has_permission(manager_membership, "business.finance.update")
        )
        self.assertFalse(
            membership_has_permission(manager_membership, "platform.organization.update")
        )

    def test_membership_role_cannot_cross_organization_boundary(self):
        other_organization = Organization.objects.create(
            created_by=self.other_user,
            name="Other organization",
            organization_type=Organization.Type.NGO,
        )
        other_roles = ensure_default_roles(other_organization)
        with self.assertRaises(ValueError):
            assign_membership_role(self.owner_membership, other_roles["administrator"])
        self.assertEqual(
            list(self.owner_membership.membership_roles.values_list("role__key", flat=True)),
            ["owner"],
        )

