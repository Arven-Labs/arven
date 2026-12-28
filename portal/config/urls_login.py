"""Rotas do processo do login: as páginas de quem usa um navegador. Ele não tem a chave."""

from django.urls import path

from apps.accounts import views as accounts
from apps.oauth import authorize, pages_devices, views

urlpatterns = [
    path("", accounts.home),
    path("login", accounts.login),
    path("login/callback", accounts.callback),
    path("logout", accounts.logout),
    path("devices", pages_devices.device_list),
    path("devices/disconnect-all", pages_devices.disconnect_all),
    # O anchor o chama no navegador (ADR 0011, item 1). Só cria o code, não assina.
    path("oauth/authorize", authorize.authorize),
    path("oauth/revoke", views.revoke),
]
