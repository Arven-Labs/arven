"""A fronteira HTTP do `token` (ADR 0011)."""

from django.http import HttpResponse


def token(request):
    return HttpResponse(status=501)
