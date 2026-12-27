"""Os aparelhos conectados de uma conta (ADR 0011, itens 6 e 8)."""

import uuid
from datetime import datetime

from django.utils import timezone


def active(account_id: uuid.UUID, now: datetime) -> list:
    return []


def disconnect(account_id: uuid.UUID, credential_id: int, now: datetime) -> bool:
    return False


def disconnect_all(account_id: uuid.UUID, signed_at: float, clock=timezone.now) -> datetime | None:
    return None
