"""Invitation email delivery."""
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

from .tokens import make_invitation_token, hash_invitation_token


def create_invitation(request, organization, email, invited_by, role):
    token = make_invitation_token()
    from .models import OrganizationInvitation

    invitation = OrganizationInvitation.objects.create(
        organization=organization,
        email=email,
        invited_by=invited_by,
        role=role,
        token_hash=hash_invitation_token(token),
    )
    accept_url = request.build_absolute_uri(
        reverse(
            "memberships:invitation_accept",
            kwargs={"invitation_id": invitation.pk, "token": token},
        )
    )
    message = render_to_string(
        "memberships/email/invitation.txt",
        {"organization": organization, "invitation": invitation, "accept_url": accept_url},
    )
    send_mail(
        subject=f"Invitation to join {organization.name} on Nexalix",
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
        fail_silently=False,
    )
    return invitation
