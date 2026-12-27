"""Limite de taxa do `token` (ADR 0011, item 10): contador por janela fixa, no Postgres."""

from django.utils import timezone

WINDOW_SECONDS = 600
IP_LIMIT = 300
CREDENTIAL_LIMIT = 30
SWEEP_BATCH = 100

# Os testes trocam o relógio.
clock = timezone.now


def client_ip(request):
    return request.META.get("REMOTE_ADDR")


def retry_after(ip, credential):
    return None


def sweep(now, batch=None):
    return 0
