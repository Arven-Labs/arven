from django.db import models


class RateWindow(models.Model):
    """Contador do limite de taxa numa janela (ADR 0011, item 10). A chave é um HMAC do escopo,
    do valor que o chamador deu e do início da janela: nem um nem outro é guardado."""

    key = models.CharField(max_length=64)
    window_start = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key"], name="rate_window_key_unique")]
