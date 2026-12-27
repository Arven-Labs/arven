"""As páginas dos aparelhos conectados."""

from django.http import HttpResponse

from apps.accounts.pages import page


@page("GET", "POST")
def device_list(request):
    return HttpResponse()


@page("GET", "POST")
def disconnect_all(request):
    return HttpResponse()
