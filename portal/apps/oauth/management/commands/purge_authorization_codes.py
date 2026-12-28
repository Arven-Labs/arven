from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.oauth.exchange import purge_codes

# Em lotes, para limitar o que cada comando apaga. Sem índice em `created_at`, a leitura ainda é
# da tabela.
BATCH = 1000


class Command(BaseCommand):
    help = "Apaga os codes de login com mais de 24 horas. Agendar."

    def handle(self, *args, **options):
        total = 0
        while deleted := purge_codes(timezone.now(), BATCH):
            total += deleted
        self.stdout.write(f"{total} códigos de login apagados")
