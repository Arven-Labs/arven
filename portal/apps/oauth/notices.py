"""O envio dos avisos de computador conectado (ADR 0011, itens 8 e 12a).

Cada aviso sai pelo menos uma vez: se o processo morrer entre o envio e o apagamento, ou o envio
passar de `RETRY_AFTER`, ele sai de novo. Um servidor que aceite a mensagem e não responda no prazo
a recebe de novo a cada tentativa."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from smtplib import SMTPDataError, SMTPNotSupportedError, SMTPRecipientsRefused
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import mail
from django.db.models import F, Q

from apps.oauth.models import IssueNotice

logger = logging.getLogger(__name__)

# Entre uma tentativa e outra. Também é o quanto uma execução fica dona do aviso.
RETRY_AFTER = timedelta(minutes=10)
# Contado de `created_at`. Só descarta o aviso que o servidor, respondendo, recusou.
GIVE_UP_AFTER = timedelta(hours=24)
SUBJECT = "Um computador foi conectado à sua conta Arven"
# As falhas que são deste aviso. O `ValueError` é o backend recusando o endereço.
REFUSED = (SMTPRecipientsRefused, SMTPDataError, SMTPNotSupportedError, ValueError)
_ZONE = ZoneInfo("America/Sao_Paulo")


class MailUnavailable(Exception):
    """O envio em si falhou: a execução para e nada é descartado. Leva só a classe do erro."""


def send_pending(clock: Callable[[], datetime]) -> int:
    """Envia o que está pendente e devolve quantos avisos o servidor recusou.

    Nenhuma transação fica aberta durante o envio. O log não leva o endereço, nem a mensagem do
    erro, que costuma trazê-lo."""
    # O nunca tentado primeiro: um aviso que derrube a execução não fica na frente para sempre.
    order = (F("attempted_at").asc(nulls_first=True), "created_at", "pk")
    pending = list(IssueNotice.objects.order_by(*order))
    if not pending:
        return 0
    server = mail.mailers.default
    try:
        server.open()
    except Exception as error:
        # `from None`: a causa traria o texto do servidor para o traceback.
        raise MailUnavailable(type(error).__name__) from None
    try:
        return _send_each(server, pending, clock)
    finally:
        server.close()


def _send_each(server, pending: list[IssueNotice], clock: Callable[[], datetime]) -> int:
    refused = 0
    for notice in pending:
        now = clock()
        # Outra execução pode estar com este, ou ele pode ter acabado de falhar.
        due = Q(attempted_at__isnull=True) | Q(attempted_at__lte=now - RETRY_AFTER)
        row = IssueNotice.objects.filter(pk=notice.pk)
        if not row.filter(due).update(attempted_at=now):
            continue
        message = mail.EmailMessage(SUBJECT, _body(notice.created_at), None, [notice.email])
        try:
            server.send_messages([message])
        except REFUSED as error:
            refused += 1
            _log_not_sent(notice, error)
            if now - notice.created_at >= GIVE_UP_AFTER:
                row.delete()
                logger.error("notice %s from %s given up", notice.pk, notice.created_at.isoformat())
        except Exception as error:
            _log_not_sent(notice, error)
            raise MailUnavailable(type(error).__name__) from None
        else:
            row.delete()
    return refused


def _log_not_sent(notice: IssueNotice, error: Exception) -> None:
    logger.warning(
        "notice %s from %s not sent: %s",
        notice.pk,
        notice.created_at.isoformat(),
        type(error).__name__,
    )


def _body(connected_at: datetime) -> str:
    when = connected_at.astimezone(_ZONE).strftime("%d/%m/%Y %H:%M")
    return (
        f"Um computador foi conectado à sua conta Arven em {when}. "
        "Se foi você, não precisa fazer nada. "
        "Se não foi, troque a sua senha e depois use Desconectar todos em "
        f"{settings.PORTAL_ORIGIN}/devices."
    )
