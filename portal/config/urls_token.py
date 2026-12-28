"""Rotas do processo do token, o único com a chave de assinatura."""

from django.urls import path

from apps.oauth import authorize, views

# Os caminhos são os que o anchor já chama (ADR 0011, item 1).
urlpatterns = [
    path("oauth/token", views.token),
    path("oauth/revoke", views.revoke),
    path("oauth/authorize", authorize.authorize),
]
