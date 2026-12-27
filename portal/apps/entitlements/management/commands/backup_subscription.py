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
# Travas contra erro de digitação, não são regra de produto.
MAX_QUOTA_GIB = 1024
MAX_DAYS_AHEAD = 400
# Um token vale perto de 1 h e o gateway não consulta o portal; um envio aceito ainda corre
# até cerca de 68 min (ADR 0009, item 6).
STILL_WRITING = "um token já emitido ainda grava por até cerca de 2 h"


def parse_quota(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= MAX_QUOTA_GIB:
        raise CommandError(f"cota inválida: use um inteiro de 1 a {MAX_QUOTA_GIB} (GiB)")
    return int(text) * GIB


def parse_end(text: str, now: datetime) -> datetime:
    """O fim de quem pagou até o dia `text`, inclusive: 00:00 do dia seguinte."""
    invalid = CommandError("data inválida: use AAAA-MM-DD")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise invalid
    try:
        last_paid_day = date.fromisoformat(text)
    except ValueError:
        raise invalid from None
    # Antes de somar um dia: o teto também tira o `OverflowError` de 9999-12-31.
    if (last_paid_day - now.astimezone(ZONE).date()).days > MAX_DAYS_AHEAD:
        raise CommandError(f"data longe demais: no máximo {MAX_DAYS_AHEAD} dias a partir de hoje")
    ends_at = datetime.combine(last_paid_day + timedelta(days=1), time(), ZONE)
    if ends_at <= now:
        raise CommandError("data no passado: o último dia pago é hoje ou depois")
    return ends_at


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
        local = subscription.ends_at.astimezone(ZONE)
        if local.time() == time():
            # O mesmo dia que se digita em `--until`.
            ends = f"último dia pago {local.date() - timedelta(days=1)}"
        else:
            ends = f"fim {local:%Y-%m-%d %H:%M} ({ZONE.key})"
    outcome = evaluate(subscription, now)
    if isinstance(outcome, Entitlement):
        token = f"{outcome.scope.value}, {outcome.quota_bytes / GIB:g} GiB"
    else:
        token = "nenhum (conta encerrada)" if outcome is Denial.CLOSED else "nenhum"
    quota = f"{subscription.quota_bytes / GIB:g} GiB"
    return f"conta {account.pk}: {quota}, {ends}; próximo token: {token}"


class Command(BaseCommand):
    help = "Libera, encerra e mostra a assinatura do backup de uma conta."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        grant = actions.add_parser(
            "grant", help="Libera ou renova até o último dia pago.", allow_abbrev=False
        )
        grant.add_argument("account_id")
        grant.add_argument("--until", required=True, help="Último dia pago (AAAA-MM-DD).")
        grant.add_argument("--quota-gib", required=True, help=f"De 1 a {MAX_QUOTA_GIB}.")
        grant.add_argument("--reduce", action="store_true", help="Aceita fim ou cota menor.")
        grant.add_argument(
            "--reactivate-closed",
            action="store_true",
            help="Libera conta encerrada há mais de 30 dias.",
        )
        end = actions.add_parser("end", help=f"Encerra agora; {STILL_WRITING}.")
        end.add_argument("account_id")
        actions.add_parser("show", help="Mostra sem gravar.").add_argument("account_id")

    def handle(self, *args, **options):
        with transaction.atomic():
            account = find_account(options["account_id"], lock=options["action"] != "show")
            subscription = BackupSubscription.objects.filter(account=account).first()
            # Só depois da trava: a espera por ela pode atravessar o fim da assinatura.
            now = clock()
            before = describe(account, subscription, now)
            old_quota = 0 if subscription is None else subscription.quota_bytes
            if options["action"] == "grant":
                subscription = self.grant(account, subscription, now, options)
            elif options["action"] == "end":
                self.end(subscription, now)
        # Fora da transação: só se diz o que já foi gravado.
        if options["action"] == "show":
            BackupSubscription.objects.filter(account=account).update(ends_at=now)
            self.stdout.write(before)
            return
        # Não há histórico: a linha `antes` é o único registro do que foi substituído.
        self.stdout.write(f"antes: {before}")
        self.stdout.write(f"agora: {describe(account, subscription, now)}")
        # O token em circulação leva a cota de antes até vencer.
        if options["action"] == "end" or subscription.quota_bytes < old_quota:
            self.stdout.write(STILL_WRITING)

    def grant(self, account, subscription, now, options):
        quota_bytes = parse_quota(options["quota_gib"])
        ends_at = parse_end(options["until"], now)
        if subscription is None:
            subscription = BackupSubscription(account=account, started_at=now)
        else:
            if evaluate(subscription, now) is Denial.CLOSED and not options["reactivate_closed"]:
                raise CommandError(
                    "conta encerrada há mais de 30 dias. Se a exclusão dela já começou no "
                    "gateway, ele recusa envios para sempre. Para liberar assim mesmo: "
                    "--reactivate-closed"
                )
            shorter = subscription.ends_at is not None and ends_at < subscription.ends_at
            if (shorter or quota_bytes < subscription.quota_bytes) and not options["reduce"]:
                raise CommandError(
                    "o fim ou a cota ficaria menor que o atual (veja com `show`). "
                    "Para reduzir assim mesmo: --reduce"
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
