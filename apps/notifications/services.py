"""Notification delivery helpers for user-visible workflow events."""
from apps.memberships.models import OrganizationMembership

from .models import Notification


def notify_user(*, recipient, organization, actor=None, kind, title, body="", link=""):
    if organization and not OrganizationMembership.objects.filter(
        organization=organization,
        user=recipient,
        status=OrganizationMembership.Status.ACTIVE,
    ).exists():
        return None
    return Notification.objects.create(
        recipient=recipient,
        organization=organization,
        actor=actor,
        kind=kind,
        title=title,
        body=body,
        link=link,
    )


def notify_users(*, recipients, organization, actor=None, kind, title, body="", link=""):
    created = []
    seen = set()
    for recipient in recipients:
        if recipient.pk in seen or (actor and recipient.pk == actor.pk):
            continue
        seen.add(recipient.pk)
        notification = notify_user(
            recipient=recipient,
            organization=organization,
            actor=actor,
            kind=kind,
            title=title,
            body=body,
            link=link,
        )
        if notification:
            created.append(notification)
    return created
