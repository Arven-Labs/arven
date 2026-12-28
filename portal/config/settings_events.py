"""Configuração do comando que lê os eventos do Keycloak (ADR 0011, item 8)."""

import os

from django.core.exceptions import ImproperlyConfigured

from apps.accounts.issuer_url import invalid_url_reason
from config.settings import *  # noqa: F403
from config.settings import _env

# Endereço próprio: o proxy público não publica a API de administração (ADR 0016).
KEYCLOAK_ADMIN_URL = _env("ARVEN_PORTAL_KEYCLOAK_ADMIN_URL").rstrip("/")
if reason := invalid_url_reason(KEYCLOAK_ADMIN_URL):
    raise ImproperlyConfigured(f"ARVEN_PORTAL_KEYCLOAK_ADMIN_URL {reason}")
# A conta de serviço que só lê os eventos; não é o cliente do login.
EVENTS_CLIENT_ID = _env("ARVEN_PORTAL_EVENTS_CLIENT_ID")
EVENTS_CLIENT_SECRET = _env("ARVEN_PORTAL_EVENTS_CLIENT_SECRET")

if "ARVEN_PORTAL_SIGNING_KEY_FILE" in os.environ:
    raise ImproperlyConfigured(
        "ARVEN_PORTAL_SIGNING_KEY_FILE must not be set in the events command"
    )
