"""Configuração do processo do login (ADR 0016, item 2): sem a chave de assinatura."""

import os

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F403

ROOT_URLCONF = "config.urls_login"

# Um serviço do token que perdesse o comando subiria como login, com a chave montada.
if "ARVEN_PORTAL_SIGNING_KEY_FILE" in os.environ:
    raise ImproperlyConfigured("ARVEN_PORTAL_SIGNING_KEY_FILE must not be set in the login process")
# Quem atende a internet não lê os eventos das contas.
if "ARVEN_PORTAL_EVENTS_CLIENT_SECRET_" in os.environ:
    raise ImproperlyConfigured(
        "ARVEN_PORTAL_EVENTS_CLIENT_SECRET must not be set in the login process"
    )
