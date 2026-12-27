"""A liberação manual da assinatura do backup (ADR 0007): quem roda é o operador, no servidor."""

import re
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.entitlements.policy import Denial, Entitlement, evaluate

clock = timezone.now

# O dia que o operador digita é o dia de quem paga.
ZONE = ZoneInfo("America/Sao_Paulo")
GIB = 1024**3
# Trava contra erro de digitação, não é regra de produto.
MAX_QUOTA_GIB = 1024


def parse_quota(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= MAX_QUOTA_GIB:
        raise CommandError(f"cota inválida: use um inteiro de 1 a {MAX_QUOTA_GIB} (GiB)")
    return int(text) * GIB


def parse_end(text: str) -> datetime:
    """O fim de quem pagou até o dia `text`, inclusive: 00:00 do dia seguinte."""
    invalid = CommandError("data inválida: use AAAA-MM-DD")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise invalid
    try:
        following = date.fromisoformat(text) + timedelta(days=1)
    except ValueError, OverflowError:
        raise invalid from None
    return datetime.combine(following, time(), ZONE)


def find_account(text: str, *, lock: bool) -> Account:
    try:
        account_id = uuid.UUID(text)
    except ValueError:
        raise CommandError("account_id não é um UUID") from None
    accounts = Account.objects.all()
    if lock:
        # A mesma trava da troca do code (`apps/oauth/exchange.py`).
        accounts = accounts.select_for_update(no_key=True)
    try:
        return accounts.get(pk=account_id)
    except Account.DoesNotExist:
        raise CommandError("a conta não existe; este comando não cria conta") from None


def describe(account: Account, subscription: BackupSubscription | None, now: datetime) -> str:
    if subscription is None:
        return f"conta {account.pk}: sem assinatura"
    ends = "sem fim"
    if subscription.ends_at is not None:
        ends = f"fim {subscription.ends_at.astimezone(ZONE):%Y-%m-%d %H:%M} ({ZONE.key})"
    outcome = evaluate(subscription, now)
    if isinstance(outcome, Entitlement):
        token = f"{outcome.scope.value}, {outcome.quota_bytes / GIB:g} GiB"
    else:
        token = "nenhum (conta encerrada)" if outcome is Denial.CLOSED else "nenhum"
    return (
        f"conta {account.pk}: {subscription.quota_bytes / GIB:g} GiB, {ends}; token agora: {token}"
    )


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
        with transaction.atomic():
            account = find_account(options["account_id"], lock=options["action"] != "show")
            subscription = BackupSubscription.objects.filter(account=account).first()
            # Só depois da trava: a espera por ela pode atravessar o fim da assinatura.
            now = clock()
            if options["action"] == "grant":
                subscription = self.grant(account, subscription, now, options)
            elif options["action"] == "end":
                self.end(subscription, now)
        # Fora da transação: só se diz o que já foi gravado.
        self.stdout.write(describe(account, subscription, now))

    def grant(self, account, subscription, now, options):
        quota_bytes = parse_quota(options["quota_gib"])
        ends_at = parse_end(options["until"])
        if ends_at <= now:
            raise CommandError("data no passado: o último dia pago é hoje ou depois")
        if subscription is None:
            subscription = BackupSubscription(account=account, started_at=now)
        elif evaluate(subscription, now) is Denial.CLOSED and not options["reactivate_closed"]:
            raise CommandError(
                "conta encerrada há mais de 30 dias. Se o prefixo dela já foi apagado, o gateway "
                "recusa envios para sempre. Para liberar assim mesmo: --reactivate-closed"
            )
        subscription.ends_at = ends_at
        subscription.quota_bytes = quota_bytes
        subscription.save()
        return subscription

    def end(self, subscription, now):
        if subscription is None:
            raise CommandError("conta sem assinatura: nada a encerrar")
        if subscription.ends_at is not None and subscription.ends_at <= now:
            raise CommandError("a assinatura já terminou; a data não muda")
        subscription.ends_at = now
        subscription.save(update_fields=["ends_at"])
