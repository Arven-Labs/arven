"""Entrar, sair e a página mínima do portal."""

from django.http import HttpResponse


def home(request):
    return HttpResponse(status=501)


def login(request):
    return HttpResponse(status=501)


def callback(request):
    return HttpResponse(status=501)


def logout(request):
    return HttpResponse(status=501)
