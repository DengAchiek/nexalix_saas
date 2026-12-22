"""Recipient-only inbox and read-state actions for in-app notifications."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import ListView

from apps.organizations.access import organizations_for

from .models import Notification


def notifications_for(user):
    accessible = organizations_for(user).filter(status="active")
    return Notification.objects.filter(recipient=user).filter(
        Q(organization__isnull=True) | Q(organization__in=accessible)
    ).select_related("organization", "actor")


def _safe_next(request):
    destination = request.POST.get("next", "")
    if destination and url_has_allowed_host_and_scheme(
        destination, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destination
    return "notifications:inbox"


class NotificationInboxView(LoginRequiredMixin, ListView):
    template_name = "notifications/inbox.html"
    context_object_name = "notifications"
    paginate_by = 40

    def get_queryset(self):
        queryset = notifications_for(self.request.user)
        state = self.request.GET.get("state", "").strip()
        if state == "unread":
            queryset = queryset.filter(read_at__isnull=True)
        elif state == "read":
            queryset = queryset.filter(read_at__isnull=False)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "selected_state": self.request.GET.get("state", "").strip(),
            "unread_count": notifications_for(self.request.user).filter(read_at__isnull=True).count(),
        })
        return context


class NotificationMarkReadView(LoginRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        notification = notifications_for(request.user).filter(pk=kwargs.get("notification_id")).first()
        if notification is None:
            raise Http404
        notification.mark_read()
        return redirect(_safe_next(request))


class NotificationMarkAllReadView(LoginRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        notifications_for(request.user).filter(read_at__isnull=True).update(read_at=timezone.now())
        return redirect(_safe_next(request))
