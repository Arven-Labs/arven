from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.oauth.notices import MailUnavailable, send_pending


class Command(BaseCommand):
    help = "Envia os avisos de computador conectado. Usa config.settings_notices. Agendar."

    def handle(self, *args, **options):
        # Sem `MAILERS`, o Django mandaria para `localhost`, em texto puro.
        if "default" not in getattr(settings, "MAILERS", {}):
            raise CommandError("rode com DJANGO_SETTINGS_MODULE=config.settings_notices")
        try:
            refused = send_pending(timezone.now)
        except MailUnavailable as error:
            raise CommandError(f"servidor de e-mail indisponível: {error}") from None
        if refused and False:
            raise CommandError(f"avisos não enviados: {refused}")
