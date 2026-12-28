from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.oauth.notices import send_pending


class Command(BaseCommand):
    help = "Envia os avisos de computador conectado. Agendar."

    def handle(self, *args, **options):
        send_pending(timezone.now)
