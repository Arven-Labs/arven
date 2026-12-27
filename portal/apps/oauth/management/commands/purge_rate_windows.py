from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Apaga os contadores de limite de taxa de janelas vencidas. Agendar (P-13)."

    def handle(self, *args, **options):
        pass
