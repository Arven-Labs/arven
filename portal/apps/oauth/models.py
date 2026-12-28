from django.db import models
from django.utils import timezone

from apps.accounts.models import Account


class AuthorizationCode(models.Model):
    """O code de uso único do login (ADR 0011, item 4). Só o hash é guardado. O prazo não mora
    aqui: quem o aplica é a troca, a partir de `created_at`."""

    code_hash = models.CharField(max_length=64)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    code_challenge = models.CharField(max_length=43)
    redirect_uri = models.CharField(max_length=100)
    created_at = models.DateTimeField(default=timezone.now)
    used_at = models.DateTimeField(null=True, blank=True)
    # Quando a senha foi digitada no login que consentiu (`auth_time`). Vazio só em linha antiga.
    authenticated_at = models.DateTimeField(null=True, blank=True)
    # Digitado no consentimento; a troca o copia para a credencial.
    # O padrão no banco deixa o código de antes desta coluna seguir conectando aparelhos.
    label = models.CharField(max_length=40, blank=True, default="", db_default="")
    # A credencial que este code emitiu: o reuso a revoga.
    credential = models.ForeignKey(
        "DeviceCredential", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code_hash"], name="code_hash_unique"),
            models.CheckConstraint(
                condition=models.Q(code_hash__regex=r"^[0-9a-f]{64}$"),
                name="code_hash_is_sha256_hex",
            ),
            models.CheckConstraint(
                condition=models.Q(code_challenge__regex=r"^[A-Za-z0-9_-]{43}$"),
                name="code_challenge_is_s256",
            ),
            # Vazia, o Authlib não compararia a `redirect_uri` da troca.
            models.CheckConstraint(
                condition=models.Q(
                    redirect_uri__regex=r"^http://127\.0\.0\.1:[0-9]{1,5}/callback$"
                ),
                name="code_redirect_uri_is_loopback",
            ),
        ]


class DeviceCredential(models.Model):
    """A credencial de renovação de um dispositivo. Só o hash é guardado (ADR 0011, item 6)."""

    token_hash = models.CharField(max_length=64)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    device_id = models.CharField(max_length=32)
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    # O do code que a emitiu. Vazio só em linha antiga, e aí vale `created_at`.
    authenticated_at = models.DateTimeField(null=True, blank=True)
    # O nome que a pessoa deu ao aparelho. Não prova qual é (ADR 0011, item 12b).
    label = models.CharField(max_length=40, blank=True, default="", db_default="")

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
                condition=models.Q(device_id__regex=r"^[0-9a-f]{32}$"),
                name="credential_device_id_is_32_hex",
            ),
        ]


class IssueNotice(models.Model):
    """Um aviso de computador conectado ainda não enviado (ADR 0011, item 12a). Nasce na mesma
    transação da credencial e é apagado no envio."""

    email = models.CharField(max_length=254)
    created_at = models.DateTimeField()
    # A última tentativa: outra só depois de um intervalo.
    attempted_at = models.DateTimeField(null=True, blank=True)
