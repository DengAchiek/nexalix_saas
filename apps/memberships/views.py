"""Membership, invitation, and active-organization workflows."""
import hmac
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from apps.audit.services import record_audit_event
from apps.notifications.services import notify_user
from apps.core.tenant import set_active_organization
from apps.organizations.access import organizations_for, organizations_with_permission_for
from apps.organizations.models import Organization
from apps.permissions.models import Role
from apps.permissions.services import (
    assign_membership_role,
    user_has_organization_permission,
)
from apps.subscriptions.services import organization_can_add_member

from .emails import create_invitation
from .forms import InvitationForm, RoleAssignmentForm
from .models import OrganizationInvitation, OrganizationMembership
from .tokens import hash_invitation_token

User = get_user_model()


def _organization_for_user(user, organization_id, *, permission_code=None):
    try:
        organization_id = UUID(str(organization_id))
    except (TypeError, ValueError, AttributeError):
        raise Http404
    queryset = (
        organizations_with_permission_for(user, permission_code)
        if permission_code
        else organizations_for(user)
    )
    return get_object_or_404(queryset, pk=organization_id)


def _team_context(organization, user, form=None):
    can_manage = user_has_organization_permission(user, organization, "platform.members.manage")
    can_assign_roles = user_has_organization_permission(user, organization, "platform.roles.assign")
    can_invite = (
        user_has_organization_permission(user, organization, "platform.members.invite")
        and can_assign_roles
    )
    invitations = OrganizationInvitation.objects.none()
    if can_manage or can_invite:
        invitations = organization.invitations.filter(
            accepted_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).select_related("invited_by")
    memberships = list(
        organization.memberships.filter(
            status=OrganizationMembership.Status.ACTIVE
        ).select_related("user", "organization").prefetch_related("membership_roles__role")
    )
    roles = organization.roles.exclude(key=Role.Key.OWNER).order_by("name")
    default_role = roles.filter(key=Role.Key.STAFF).first()
    for membership in memberships:
        assignments = list(membership.membership_roles.all())
        current_role = assignments[0].role if assignments else None
        membership.display_role = "Owner" if membership.is_owner else (
            current_role.name if current_role else "Member"
        )
        membership.role_form = RoleAssignmentForm(
            organization=organization,
            initial={"role": current_role or default_role},
        )
    return {
        "organization": organization,
        "memberships": memberships,
        "pending_invitations": invitations,
        "can_manage": can_manage,
        "can_invite": can_invite,
        "can_assign_roles": can_assign_roles,
        "invitation_form": form or InvitationForm(organization=organization),
    }


class TeamView(LoginRequiredMixin, View):
    def get(self, request, organization_id):
        organization = _organization_for_user(request.user, organization_id)
        if not user_has_organization_permission(
            request.user, organization, "platform.members.view"
        ):
            raise PermissionDenied
        return render(request, "memberships/team.html", _team_context(organization, request.user))


class InviteMemberView(LoginRequiredMixin, View):
    def post(self, request, organization_id):
        organization = _organization_for_user(
            request.user,
            organization_id,
            permission_code="platform.members.invite",
        )
        if not user_has_organization_permission(request.user, organization, "platform.roles.assign"):
            raise PermissionDenied
        form = InvitationForm(request.POST, organization=organization)
        if not form.is_valid():
            return render(
                request,
                "memberships/team.html",
                _team_context(organization, request.user, form),
                status=400,
            )

        email = form.cleaned_data["email"]
        already_member = OrganizationMembership.objects.filter(
            organization=organization,
            status=OrganizationMembership.Status.ACTIVE,
            user__email__iexact=email,
        ).exists()
        if already_member:
            form.add_error("email", "This person is already an active organization member.")
            return render(
                request,
                "memberships/team.html",
                _team_context(organization, request.user, form),
                status=400,
            )

        invited_account = User.objects.filter(email__iexact=email).only(
            "account_type", "is_staff"
        ).first()
        if (
            invited_account
            and not invited_account.is_staff
            and invited_account.account_type != organization.organization_type
        ):
            form.add_error("email", "This address cannot join this workspace.")
            return render(
                request,
                "memberships/team.html",
                _team_context(organization, request.user, form),
                status=400,
            )

        now = timezone.now()
        reserved_seats = (
            organization.memberships.filter(status=OrganizationMembership.Status.ACTIVE).count()
            + organization.invitations.filter(
                accepted_at__isnull=True,
                revoked_at__isnull=True,
                expires_at__gt=now,
            ).exclude(email__iexact=email).count()
        )
        if not organization_can_add_member(organization, active_member_count=reserved_seats):
            form.add_error("email", "This organization has reached its plan's user limit.")
            return render(
                request,
                "memberships/team.html",
                _team_context(organization, request.user, form),
                status=400,
            )
        OrganizationInvitation.objects.filter(
            organization=organization,
            email__iexact=email,
            accepted_at__isnull=True,
            revoked_at__isnull=True,
        ).update(revoked_at=now)
        try:
            invitation = create_invitation(
                request,
                organization,
                email,
                request.user,
                form.cleaned_data["role"],
            )
        except IntegrityError:
            form.add_error("email", "A pending invitation already exists for this address.")
            return render(
                request,
                "memberships/team.html",
                _team_context(organization, request.user, form),
                status=400,
            )

        record_audit_event(
            organization=organization, actor=request.user,
            action="membership.invitation.created", resource_type="membership.invitation",
            resource_id=invitation.pk, summary="Organization invitation created",
            metadata={"role": form.cleaned_data["role"].key}, request=request,
        )
        messages.success(request, f"Invitation sent to {invitation.email}.")
        return redirect("memberships:team", organization_id=organization.pk)


class RemoveMemberView(LoginRequiredMixin, View):
    def post(self, request, organization_id, membership_id):
        organization = _organization_for_user(
            request.user,
            organization_id,
            permission_code="platform.members.manage",
        )
        membership = get_object_or_404(
            organization.memberships.filter(
                status=OrganizationMembership.Status.ACTIVE,
            ).exclude(user_id=organization.created_by_id),
            pk=membership_id,
        )
        membership.status = OrganizationMembership.Status.REMOVED
        membership.save(update_fields=["status", "updated_at"])
        record_audit_event(
            organization=organization, actor=request.user,
            action="membership.member.removed", resource_type="membership.member",
            resource_id=membership.pk, summary="Organization member removed",
            request=request,
        )
        messages.success(request, f"{membership.user.display_name} was removed from the organization.")
        return redirect("memberships:team", organization_id=organization.pk)


class RevokeInvitationView(LoginRequiredMixin, View):
    def post(self, request, organization_id, invitation_id):
        organization = _organization_for_user(
            request.user,
            organization_id,
            permission_code="platform.members.manage",
        )
        invitation = get_object_or_404(
            organization.invitations.filter(
                accepted_at__isnull=True,
                revoked_at__isnull=True,
            ),
            pk=invitation_id,
        )
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["revoked_at"])
        record_audit_event(
            organization=organization, actor=request.user,
            action="membership.invitation.revoked", resource_type="membership.invitation",
            resource_id=invitation.pk, summary="Organization invitation revoked",
            request=request,
        )
        messages.success(request, f"The invitation to {invitation.email} was revoked.")
        return redirect("memberships:team", organization_id=organization.pk)


class AcceptInvitationView(LoginRequiredMixin, View):
    template_name = "memberships/accept_invitation.html"
    invalid_template_name = "memberships/invitation_invalid.html"
    wrong_account_template_name = "memberships/invitation_wrong_account.html"
    wrong_workspace_template_name = "memberships/invitation_wrong_workspace.html"

    @staticmethod
    def get_invitation(invitation_id, token, *, for_update=False):
        try:
            invitation_id = UUID(str(invitation_id))
        except (TypeError, ValueError, AttributeError):
            return None
        queryset = OrganizationInvitation.objects.select_related("organization", "invited_by").filter(
            pk=invitation_id,
            accepted_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
            organization__status=Organization.Status.ACTIVE,
        )
        if for_update:
            queryset = queryset.select_for_update()
        invitation = queryset.first()
        if invitation is None or not hmac.compare_digest(
            invitation.token_hash, hash_invitation_token(token)
        ):
            return None
        return invitation

    def _check_invitee(self, request, invitation):
        return request.user.email.casefold() == invitation.email.casefold()

    @staticmethod
    def _check_workspace_type(request, invitation):
        return (
            request.user.is_staff
            or request.user.account_type == invitation.organization.organization_type
        )

    def get(self, request, invitation_id, token):
        invitation = self.get_invitation(invitation_id, token)
        if invitation is None:
            return render(request, self.invalid_template_name, status=400)
        if not self._check_workspace_type(request, invitation):
            return render(request, self.wrong_workspace_template_name, status=403)
        if not self._check_invitee(request, invitation):
            return render(
                request,
                self.wrong_account_template_name,
                status=403,
            )
        return render(request, self.template_name, {"invitation": invitation, "token": token})

    def post(self, request, invitation_id, token):
        with transaction.atomic():
            invitation = self.get_invitation(invitation_id, token, for_update=True)
            if invitation is None:
                return render(request, self.invalid_template_name, status=400)
            if not self._check_workspace_type(request, invitation):
                return render(request, self.wrong_workspace_template_name, status=403)
            if not self._check_invitee(request, invitation):
                return render(
                    request,
                    self.wrong_account_template_name,
                    status=403,
                )

            existing_membership = OrganizationMembership.objects.filter(
                organization=invitation.organization,
                user=request.user,
                status=OrganizationMembership.Status.ACTIVE,
            ).exists()
            active_count = invitation.organization.memberships.filter(
                status=OrganizationMembership.Status.ACTIVE,
            ).count()
            if not existing_membership and not organization_can_add_member(
                invitation.organization,
                active_member_count=active_count,
            ):
                return render(
                    request,
                    self.invalid_template_name,
                    {"limit_reached": True},
                    status=409,
                )

            membership, created = OrganizationMembership.objects.get_or_create(
                organization=invitation.organization,
                user=request.user,
                defaults={"invited_by": invitation.invited_by},
            )
            if not created and membership.status != OrganizationMembership.Status.ACTIVE:
                membership.status = OrganizationMembership.Status.ACTIVE
                membership.invited_by = invitation.invited_by
                membership.joined_at = timezone.now()
                membership.save(update_fields=["status", "invited_by", "joined_at", "updated_at"])

            role = invitation.role
            if role is None or role.organization_id != invitation.organization_id or role.key == Role.Key.OWNER:
                role = invitation.organization.roles.filter(key=Role.Key.STAFF).first()
            if role is None:
                raise Http404
            assign_membership_role(membership, role, assigned_by=invitation.invited_by)
            invitation.accepted_at = timezone.now()
            invitation.save(update_fields=["accepted_at"])
            record_audit_event(
                organization=invitation.organization, actor=request.user,
                action="membership.invitation.accepted", resource_type="membership.invitation",
                resource_id=invitation.pk, summary="Organization invitation accepted",
                metadata={"role": role.key}, request=request,
            )
            if invitation.invited_by_id and invitation.invited_by_id != request.user.pk:
                notify_user(
                    recipient=invitation.invited_by, organization=invitation.organization,
                    actor=request.user, kind="membership.invitation.accepted",
                    title="An organization invitation was accepted",
                    body="A new member joined your organization.",
                    link=reverse("memberships:team", kwargs={"organization_id": invitation.organization_id}),
                )
            set_active_organization(request, invitation.organization)

        messages.success(request, f"You joined {invitation.organization.name}.")
        return redirect("organizations:detail", pk=invitation.organization_id)


class SwitchOrganizationView(LoginRequiredMixin, View):
    def post(self, request):
        organization = _organization_for_user(
            request.user,
            request.POST.get("organization_id"),
        )
        if organization.status != Organization.Status.ACTIVE:
            raise Http404
        set_active_organization(request, organization)
        messages.success(request, f"Switched to {organization.name}.")

        next_url = request.POST.get("next")
        if not next_url or not url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            next_url = reverse("accounts:workspace")
        return redirect(next_url)


class ChangeMemberRoleView(LoginRequiredMixin, View):
    def post(self, request, organization_id, membership_id):
        organization = _organization_for_user(
            request.user,
            organization_id,
            permission_code="platform.roles.assign",
        )
        membership = get_object_or_404(
            organization.memberships.filter(status=OrganizationMembership.Status.ACTIVE)
            .exclude(user_id=organization.created_by_id),
            pk=membership_id,
        )
        form = RoleAssignmentForm(request.POST, organization=organization)
        if not form.is_valid():
            context = _team_context(organization, request.user)
            target = next(
                (item for item in context["memberships"] if item.pk == membership.pk),
                None,
            )
            if target is not None:
                target.role_form = form
            return render(
                request,
                "memberships/team.html",
                context,
                status=400,
            )
        try:
            assign_membership_role(
                membership,
                form.cleaned_data["role"],
                assigned_by=request.user,
            )
        except ValueError:
            raise Http404
        record_audit_event(
            organization=organization, actor=request.user,
            action="membership.role.changed", resource_type="membership.member",
            resource_id=membership.pk, summary="Organization member role changed",
            metadata={"role": form.cleaned_data["role"].key}, request=request,
        )
        messages.success(request, f"{membership.user.display_name}'s organization role was updated.")
        return redirect("memberships:team", organization_id=organization.pk)
