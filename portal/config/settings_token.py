"""Configuração do processo do token (ADR 0016, item 2): só as rotas que assinam e revogam."""

import os

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F403

ROOT_URLCONF = "config.urls_token"

# Quem atende a internet não lê os eventos das contas.
if "ARVEN_PORTAL_EVENTS_CLIENT_SECRET_" in os.environ:
    raise ImproperlyConfigured(
        "ARVEN_PORTAL_EVENTS_CLIENT_SECRET must not be set in the token process"
    )
