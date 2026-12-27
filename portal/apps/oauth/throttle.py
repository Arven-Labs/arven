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
    first_of_a_bucket = False
    for scope, value, limit in buckets:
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
            " SELECT id FROM oauth_ratewindow WHERE window_start < %s"
            " ORDER BY window_start LIMIT %s FOR UPDATE SKIP LOCKED"
            ") DELETE FROM oauth_ratewindow WHERE id IN (SELECT id FROM doomed)",
            [cutoff, batch],
        )
        return cursor.rowcount


@contextmanager
def _short_transaction(statement_timeout, lock_timeout):
    """Prazo por comando, menor que o da conexão, porque o anchor espera só 20 s pela resposta.

    Somados os tetos, o limitador acrescenta até 2,5 s à troca do code (um balde e a limpeza) e
    4,5 s à renovação (dois baldes). A troca já podia passar dos 20 s antes dele (P-13): no pior
    caso vai a 29,5 s. A renovação vai a 21,5 s e pode ser repetida.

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
        cursor.execute("SELECT count FROM oauth_ratewindow WHERE key = %s", [key])
        seen = cursor.fetchone()
        if seen and seen[0] >= limit:
            return None
        total = seen[0] + 1 if seen else 1
        cursor.execute(
            "INSERT INTO oauth_ratewindow (key, window_start, count) VALUES (%s, %s, %s)"
            " ON CONFLICT (key) DO UPDATE SET count = %s RETURNING count",
            [key, window_start, total, total],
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
