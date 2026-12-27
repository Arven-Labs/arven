"""Limite de taxa (ADR 0011, item 10): contador por janela fixa, no Postgres.

A janela faz parte da chave, então não há o que zerar, e a tabela não liga o mesmo endereço
entre duas janelas. Não protege o banco de volume (cada pedido escreve nele): isso é do proxy.

Quem chama diz os baldes; este app não sabe o que é uma credencial nem um login.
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

WINDOW_SECONDS = 600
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


def retry_after(buckets):
    """Conta o pedido. Devolve `None`, ou os segundos até a janela virar se um balde encheu.

    `buckets` é uma lista de `(escopo, valor, limite)`, contada em ordem até o primeiro cheio: os
    que vêm depois dele não ganham linha. Uma chamada por pedido, por causa da limpeza.
    """
    now = clock()
    start = int(now.timestamp()) // WINDOW_SECONDS * WINDOW_SECONDS
    first_of_a_bucket = False
    for scope, value, limit in buckets:
        # O sal é o nome antigo do módulo, mantido: só precisa ser um rótulo fixo.
        key = salted_hmac(
            "apps.oauth.throttle", f"{scope}\n{start}\n{value}", algorithm="sha256"
        ).hexdigest()
        count = _count(key, datetime.fromtimestamp(start, UTC), limit)
        if count is None:
            # Qual balde encheu, nunca o valor: um cliente em laço e um proxy que entrega o mesmo
            # endereço para todos dão o mesmo 429.
            logger.warning("rate limit reached: %s bucket", scope)
            return math.ceil(start + WINDOW_SECONDS - now.timestamp())
        first_of_a_bucket = first_of_a_bucket or count == 1
    # Balde novo: a hora de apagar um pouco do que venceu, uma vez por pedido.
    if first_of_a_bucket:
        _sweep_quietly(now)
    return None


def sweep(now, batch=None):
    """Apaga até `batch` contadores com mais de duas janelas de idade e diz quantos foram."""
    cutoff = now - timedelta(seconds=2 * WINDOW_SECONDS)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "WITH doomed AS MATERIALIZED ("
            " SELECT id FROM throttle_ratewindow WHERE window_start < %s"
            " ORDER BY window_start LIMIT %s FOR UPDATE SKIP LOCKED"
            ") DELETE FROM throttle_ratewindow WHERE id IN (SELECT id FROM doomed)",
            [cutoff, batch],
        )
        return cursor.rowcount


@contextmanager
def _short_transaction(statement_timeout, lock_timeout):
    """Prazo por comando, menor que o da conexão, porque há quem espere pela resposta.

    O prazo vale até o fim da transação. Dentro de outra (um teste, ou `ATOMIC_REQUESTS`), ele
    continuaria valendo para o resto dela.
    """
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('statement_timeout', %s, true),"
            " set_config('lock_timeout', %s, true)",
            [statement_timeout, lock_timeout],
        )
        yield cursor


def _count(key, window_start, limit):
    """Uma instrução só, para duas contagens simultâneas não lerem o mesmo número. `None` é
    balde cheio, e aí o contador não muda (a linha ainda é travada)."""
    with _short_transaction("2s", "1s") as cursor:
        cursor.execute(
            "INSERT INTO throttle_ratewindow (key, window_start, count) VALUES (%s, %s, 1)"
            " ON CONFLICT (key) DO UPDATE SET count = throttle_ratewindow.count + 1"
            " WHERE throttle_ratewindow.count < %s RETURNING count",
            [key, window_start, limit],
        )
        row = cursor.fetchone()
    return row[0] if row else None


def _sweep_quietly(now):
    """A limpeza é melhor esforço: a falha dela não muda a resposta do pedido."""
    try:
        # Prazo curto só aqui: o comando de expurgo não tem ninguém esperando.
        with _short_transaction("500ms", "500ms"):
            sweep(now, SWEEP_BATCH)
    except (DatabaseError, InterfaceError) as error:
        logger.warning("rate window sweep failed: %s", type(error).__name__)
