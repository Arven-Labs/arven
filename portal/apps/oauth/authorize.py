"""`/oauth/authorize`: o consentimento que entrega o code ao Anchor (ADR 0011, itens 3 e 4)."""

from django.http import HttpResponse

from apps.oauth.exchange import issue_code  # noqa: F401 - usado pela view


def authorize(request):
    return HttpResponse(status=501)
