from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.subscriptions.models import MobileMoneyPayment


class Command(BaseCommand):
    help = "Expire unused mobile-money quotes and remove their temporary wallet numbers."

    def handle(self, *args, **options):
        now = timezone.now()
        expired = MobileMoneyPayment.objects.filter(
            status=MobileMoneyPayment.Status.QUOTED,
            created_at__lt=now - timedelta(minutes=15),
        ).update(
            status=MobileMoneyPayment.Status.EXPIRED,
            phone_number="",
            updated_at=now,
        )
        self.stdout.write(self.style.SUCCESS(f"Expired {expired} mobile-money quote(s)."))
