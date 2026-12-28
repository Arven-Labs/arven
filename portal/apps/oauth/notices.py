"""O envio dos avisos de computador conectado (ADR 0011, itens 8 e 12a)."""

from collections.abc import Callable
from datetime import datetime


def send_pending(clock: Callable[[], datetime]) -> int:
    """Envia o que está pendente e devolve quantos envios falharam."""
    return 0
