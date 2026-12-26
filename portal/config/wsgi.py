"""Entrada do servidor."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

from apps.entitlements.keys import get_issuer  # noqa: E402 - depois do `django.setup()`

# O servidor não sobe sem uma chave que sirva: melhor que descobrir no primeiro pedido.
get_issuer.cache_info()
