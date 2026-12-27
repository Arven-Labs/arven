"""Limite de taxa do `token` (ADR 0011, item 10): contador por janela fixa, no Postgres.

A janela faz parte da chave, então não há o que zerar, e a tabela não liga o mesmo endereço
entre duas janelas. Não protege o banco de volume (cada pedido escreve nele): isso é do proxy.
"""

import ipaddress
import logging
import math
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import DatabaseError, InterfaceError, connection, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.oauth.renewal import TOKEN_FORMAT

WINDOW_SECONDS = 600
IP_LIMIT = 300
CREDENTIAL_LIMIT = 30
SWEEP_BATCH = 100

# Os testes trocam o relógio.
clock = timezone.now

logger = logging.getLogger(__name__)


def client_ip(request):
    """O endereço que o limite conta, ou `None` se não há um que se possa ler.

    Atrás do proxy vale o último item do `X-Forwarded-For`, o único que o cliente não escreve.
    Um IPv6 conta pelo /64, que é o que um assinante costuma receber inteiro.
    """
    if settings.SECURE_PROXY_SSL_HEADER is None:
        raw = request.META.get("REMOTE_ADDR", "")
    else:
        raw = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if address.version == 4:
        return str(address)
    # Antes do /64: todo IPv4 mapeado cai no mesmo `::/64`.
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.IPv6Network((int(address), 64), strict=False))


def retry_after(ip, credential):
    """Conta o pedido. Devolve `None`, ou os segundos até a janela virar se um balde encheu.

    O endereço vem primeiro: com ele cheio, uma credencial inventada não ganha linha.
    """
    now = clock()
    start = int(now.timestamp()) // WINDOW_SECONDS * WINDOW_SECONDS
    buckets = [("ip", ip, IP_LIMIT)]
    if TOKEN_FORMAT.fullmatch(credential):
        buckets.append(("credential", credential, CREDENTIAL_LIMIT))
    for scope, value, limit in buckets:
        key = salted_hmac(
            "apps.oauth.throttle", f"{scope}\n{start}\n{value}", algorithm="sha256"
        ).hexdigest()
        count = _count(key, datetime.fromtimestamp(start, UTC), limit)
        if count is None:
            return max(1, math.ceil(start + WINDOW_SECONDS - now.timestamp()))
        # Primeira contagem de um balde: a hora de apagar um pouco do que venceu.
        if count == 1:
            _sweep_quietly(now)
    return None


def sweep(now, batch=None):
    """Apaga até `batch` contadores com mais de duas janelas de idade e diz quantos foram."""
    cutoff = now - timedelta(seconds=2 * WINDOW_SECONDS)
    with _short_transaction() as cursor:
        cursor.execute(
            "WITH doomed AS MATERIALIZED ("
            " SELECT id FROM oauth_ratewindow WHERE window_start < %s"
            " ORDER BY window_start LIMIT %s FOR UPDATE SKIP LOCKED"
            ") DELETE FROM oauth_ratewindow WHERE id IN (SELECT id FROM doomed)",
            [cutoff, batch],
        )
        return cursor.rowcount


@contextmanager
def _short_transaction():
    """Prazo próprio: o limitador não pode gastar o tempo que o anchor espera pela resposta."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = '2s'")
        cursor.execute("SET LOCAL lock_timeout = '1s'")
        yield cursor


def _count(key, window_start, limit):
    """Uma instrução só, para duas contagens simultâneas não lerem o mesmo número. `None` é
    balde cheio, e aí nada é gravado."""
    with _short_transaction() as cursor:
        cursor.execute(
            "INSERT INTO oauth_ratewindow (key, window_start, count) VALUES (%s, %s, 1)"
            " ON CONFLICT (key) DO UPDATE SET count = oauth_ratewindow.count + 1"
            " WHERE oauth_ratewindow.count < %s RETURNING count",
            [key, window_start, limit],
        )
        row = cursor.fetchone()
    return row[0] if row else None


def _sweep_quietly(now):
    """A limpeza é melhor esforço: a falha dela não muda a resposta do pedido."""
    try:
        sweep(now, SWEEP_BATCH)
    except (DatabaseError, InterfaceError) as error:
        logger.warning("rate window sweep failed: %s", type(error).__name__)
