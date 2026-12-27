from django.core.management.base import BaseCommand

from apps.oauth import throttle

# Em lotes, para uma tabela inchada não estourar o `statement_timeout`.
BATCH = 1000


class Command(BaseCommand):
    help = "Apaga os contadores de limite de taxa de janelas vencidas. Agendar (P-13)."

    def handle(self, *args, **options):
        total = 0
        while deleted := throttle.sweep(throttle.clock(), BATCH):
            total += deleted
        self.stdout.write(f"{total} contadores apagados")
