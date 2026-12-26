"""Renovação pela credencial do dispositivo (ADR 0011, itens 6 e 9). Sem nomes do OAuth."""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

from apps.entitlements.policy import Entitlement

IDLE_LIMIT = timedelta(days=90)


@dataclass(frozen=True, slots=True)
class Renewed:
    account_id: uuid.UUID
    entitlement: Entitlement


class Refusal(Enum):
    INVALID = auto()
    CLOSED = auto()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def renew(token: str, now: datetime) -> Renewed | Refusal:
    return Refusal.INVALID
