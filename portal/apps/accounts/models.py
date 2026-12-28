import uuid
from datetime import datetime

from django.db import models
from django.utils import timezone


class Account(models.Model):
    """A conta arven. O `id` é o `account_id` do token: imutável e nunca reutilizado (ADR 0009)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    # Derruba as sessões abertas até este instante (ADR 0011, item 8).
    sessions_valid_after = models.DateTimeField(null=True, blank=True)
    # O último e-mail que o emissor declarou confirmado; vazio se o último login não trouxe um.
    # Só para mostrar e avisar: nunca para achar ou vincular uma conta (ADR 0003).
    # O padrão no banco deixa o código de antes desta coluna seguir criando contas.
    email = models.CharField(max_length=254, blank=True, default="", db_default="")
    # A senha mudou ou a conta caiu neste segundo (ADR 0011, item 8): login anterior não vale.
    # Separado de `sessions_valid_after`, que a sessão sobrevivente a um corte renova.
    logins_valid_after = models.DateTimeField(null=True, blank=True)

    def sessions_dropped(self, signed_at: float) -> bool:
        """A sessão aberta em `signed_at` foi derrubada."""
        dropped = self.sessions_valid_after
        return dropped is not None and signed_at <= dropped.timestamp()

    def login_dropped(self, authenticated_at: datetime) -> bool:
        """A senha foi digitada antes do corte, então o login não vale. No mesmo segundo, vale."""
        cut = self.logins_valid_after
        return cut is not None and authenticated_at < cut


class Identity(models.Model):
    """Quem, num emissor OIDC, é esta conta. Nunca se vincula por e-mail (ADR 0003)."""

    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    issuer = models.CharField(max_length=255)
    subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["issuer", "subject"], name="identity_unique"),
        ]
