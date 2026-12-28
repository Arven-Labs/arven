"""O envio dos avisos de computador conectado (ADR 0011, itens 8 e 12a).

Cada aviso sai pelo menos uma vez: se o processo morrer entre o envio e o apagamento, ou o envio
passar de `RETRY_AFTER`, ele sai de novo."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import mail
from django.db.models import Q

from apps.oauth.models import IssueNotice

logger = logging.getLogger(__name__)

# Entre uma tentativa e outra. Também é o quanto uma execução fica dona do aviso.
RETRY_AFTER = timedelta(minutes=10)
# Contado de `created_at`. Só descarta o que falhar ao enviar.
GIVE_UP_AFTER = timedelta(hours=24)
SUBJECT = "Um computador foi conectado à sua conta Arven"
_ZONE = ZoneInfo("America/Sao_Paulo")


def send_pending(clock: Callable[[], datetime]) -> int:
    """Envia o que está pendente e devolve quantos envios falharam.

    Nenhuma transação fica aberta durante o envio. O log não leva o endereço, nem a mensagem do
    erro, que costuma trazê-lo."""
    failed = 0
    for notice in list(IssueNotice.objects.order_by("created_at", "pk")):
        now = clock()
        # Outra execução pode estar com este, ou ele pode ter acabado de falhar.
        due = Q(attempted_at__isnull=True) | Q(attempted_at__lte=now - RETRY_AFTER)
        row = IssueNotice.objects.filter(pk=notice.pk)
        if not row.filter(due).update(attempted_at=now):
            continue
        # Qualquer erro: o backend recusa certos endereços com `ValueError`, e um aviso ruim não
        # pode parar a fila.
        try:
            mail.send_mail(SUBJECT, _body(notice.created_at), None, [notice.email])
        except Exception as error:
            failed += 1
            logger.warning(
                "notice %s from %s not sent: %s",
                notice.pk,
                notice.created_at.isoformat(),
                type(error).__name__,
            )
            if now - notice.created_at >= GIVE_UP_AFTER:
                row.delete()
                logger.error(
                    "notice %s from %s given up", notice.pk, notice.created_at.isoformat()
                )
        else:
            row.delete()
    return failed


def _body(connected_at: datetime) -> str:
    when = connected_at.astimezone(_ZONE).strftime("%d/%m/%Y %H:%M")
    return (
        f"Um computador foi conectado à sua conta Arven em {when}. "
        "Se foi você, não precisa fazer nada. "
        f"Se não foi, desconecte-o em {settings.PORTAL_ORIGIN}/devices e troque a sua senha."
    )
