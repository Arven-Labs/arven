from django.db import models

from apps.accounts.models import Account


class BackupSubscription(models.Model):
    """A assinatura do backup. `ends_at` é quando o acesso acaba; reassinar é limpá-lo."""

    account = models.OneToOneField(
        Account, on_delete=models.PROTECT, related_name="backup_subscription"
    )
    started_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    quota_bytes = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__isnull=True) | models.Q(ends_at__isnull=False),
                name="subscription_ends_after_it_starts",
            )
        ]
