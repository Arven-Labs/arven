from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.oauth.notices import send_pending


class Command(BaseCommand):
    help = "Envia os avisos de computador conectado. Usa config.settings_notices. Agendar."

    def handle(self, *args, **options):
        # Sem `MAILERS`, o Django mandaria para `localhost`, em texto puro.
        if "default" not in getattr(settings, "MAILERS", {}):
            raise CommandError("rode com DJANGO_SETTINGS_MODULE=config.settings_notices")
        if failed := send_pending(timezone.now):
            raise CommandError(f"avisos não enviados: {failed}")
