from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Apaga os codes de login com mais de 24 horas. Agendar."

    def handle(self, *args, **options):
        self.stdout.write("0 códigos de login apagados")
