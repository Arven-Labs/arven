"""O que a assinatura do backup permite em um instante (ADR 0011, item 9). Sem I/O e sem Django."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

from apps.entitlements.issuer import Scope

# Depois do fim, a conta ainda lê por este tempo, para restaurar e exportar (ADR 0009, item 6).
RETENTION = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class Entitlement:
    scope: Scope
    quota_bytes: int


class Denial(Enum):
    NO_ENTITLEMENT = auto()
    CLOSED = auto()


def evaluate(subscription, now: datetime) -> Entitlement | Denial:
    """`subscription` é None ou algo com `started_at`, `ends_at` e `quota_bytes`."""
    if subscription is None or subscription.started_at > now:
        return Denial.NO_ENTITLEMENT
    ends_at = subscription.ends_at
    if ends_at is None or ends_at > now:
        return Entitlement(Scope.BACKUP_RW, subscription.quota_bytes)
    if now - ends_at < RETENTION:
        return Entitlement(Scope.BACKUP_RO, subscription.quota_bytes)
    return Denial.CLOSED
