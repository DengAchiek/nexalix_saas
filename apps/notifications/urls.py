from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.NotificationInboxView.as_view(), name="inbox"),
    path("read-all/", views.NotificationMarkAllReadView.as_view(), name="mark_all_read"),
    path("<uuid:notification_id>/read/", views.NotificationMarkReadView.as_view(), name="mark_read"),
]
