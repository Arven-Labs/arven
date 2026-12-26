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

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["token_hash"], name="credential_hash_unique"),
            # "Ativa" aqui é não revogada. Vencida por inatividade ainda ocupa a vaga, então a
            # credencial nova do mesmo aparelho tem de revogar a antiga, vencida ou não.
            models.UniqueConstraint(
                fields=["account", "device_id"],
                condition=models.Q(revoked_at__isnull=True),
                name="one_active_credential_per_device",
            ),
            models.CheckConstraint(
                condition=models.Q(token_hash__regex=r"^[0-9a-f]{64}$"),  # noqa: S106 - é um formato
                name="credential_hash_is_sha256_hex",
            ),
            models.CheckConstraint(
                condition=models.Q(device_id__regex=r"^[0-9a-fA-F]{32}$"),
                name="credential_device_id_is_32_hex",
            ),
        ]
