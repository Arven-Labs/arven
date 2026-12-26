"""Troca do code de uso único pela credencial do dispositivo (ADR 0011, itens 4, 6 e 9).

Sem nomes do OAuth."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, auto

from django.utils import timezone

from apps.entitlements.policy import Entitlement
from apps.oauth.models import AuthorizationCode

# O teto do ADR 0011, item 4. Quem cria o code não o estica.
CODE_LIFETIME = timedelta(seconds=60)
MAX_DEVICES = 5


@dataclass(frozen=True, slots=True)
class Issued:
    account_id: uuid.UUID
    entitlement: Entitlement
    credential: str = field(repr=False)


class Denied(Enum):
    INVALID = auto()
    DEVICE_LIMIT = auto()
    NO_ENTITLEMENT = auto()
    CLOSED = auto()


def find_code(code_hash: str, now: datetime) -> AuthorizationCode | None:
    return None


def redeem(code_hash: str, device_id: str, clock=timezone.now) -> Issued | Denied:
    return Denied.INVALID
