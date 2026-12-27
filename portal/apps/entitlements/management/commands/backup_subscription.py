from django.core.management.base import BaseCommand
from django.utils import timezone

clock = timezone.now


class Command(BaseCommand):
    help = "Libera, encerra e mostra a assinatura do backup de uma conta."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        grant = actions.add_parser("grant", help="Libera ou renova até o último dia pago.")
        grant.add_argument("account_id")
        grant.add_argument("--until", required=True, help="Último dia pago (AAAA-MM-DD).")
        grant.add_argument("--quota-gib", required=True)
        grant.add_argument("--reactivate-closed", action="store_true")
        actions.add_parser("end", help="Encerra agora.").add_argument("account_id")
        actions.add_parser("show", help="Mostra sem gravar.").add_argument("account_id")

    def handle(self, *args, **options):
        pass
