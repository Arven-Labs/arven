from django.db import models
from django.utils import timezone

from apps.accounts.models import Account


class DeviceCredential(models.Model):
    """A credencial de renovação de um dispositivo. Só o hash é guardado (ADR 0011, item 6)."""

    token_hash = models.CharField(max_length=64)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    device_id = models.CharField(max_length=32)
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
