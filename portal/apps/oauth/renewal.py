"""Renovação e revogação da credencial do dispositivo (ADR 0011, itens 6, 8 e 9).

Sem nomes do OAuth."""

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

from django.db import transaction

from apps.entitlements.models import BackupSubscription
from apps.entitlements.policy import Denial, Entitlement, evaluate
from apps.oauth.models import DeviceCredential

IDLE_LIMIT = timedelta(days=90)
# 32 bytes aleatórios em base64url, sem preenchimento. A credencial e o code têm este formato.
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
DEVICE_ID_FORMAT = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True, slots=True)
class Renewed:
    account_id: uuid.UUID
    entitlement: Entitlement


class Refusal(Enum):
    INVALID = auto()
    CLOSED = auto()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def revoke(token: str, now: datetime) -> None:
    """Um `UPDATE` só (ADR 0011, item 8): não diz a quem chama se a credencial existia, e uma
    repetição não muda a data. Vale também para a parada há mais de 90 dias."""
    if not TOKEN_FORMAT.fullmatch(token):
        return
    DeviceCredential.objects.filter(token_hash=hash_token(token), revoked_at__isnull=True).update(
        revoked_at=now
    )


def renew(token: str, now: datetime) -> Renewed | Refusal:
    """Banco fora ou prazo estourado sobem como exceção: não são recusa, e quem chama
    não pode respondê-los como `invalid_grant`."""
    if not TOKEN_FORMAT.fullmatch(token):
        return Refusal.INVALID
    token_hash = hash_token(token)
    with transaction.atomic():
        # O `UPDATE` condicional é a verificação (ADR 0011, item 6): ele espera uma revogação em
        # andamento e reavalia a linha. Ler antes de gravar deixaria a revogação passar.
        used = DeviceCredential.objects.filter(
            token_hash=token_hash,
            revoked_at__isnull=True,
            last_used_at__gt=now - IDLE_LIMIT,
        ).update(last_used_at=now)
        if used != 1:
            return Refusal.INVALID
        account_id = DeviceCredential.objects.values_list("account_id", flat=True).get(
            token_hash=token_hash
        )
        subscription = BackupSubscription.objects.filter(account_id=account_id).first()
    outcome = evaluate(subscription, now)
    if isinstance(outcome, Entitlement):
        return Renewed(account_id, outcome)
    return Refusal.CLOSED if outcome is Denial.CLOSED else Refusal.INVALID
