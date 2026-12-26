import uuid

from django.db import models
from django.utils import timezone


class Account(models.Model):
    """A conta arven. O `id` é o `account_id` do token: imutável e nunca reutilizado (ADR 0009)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
