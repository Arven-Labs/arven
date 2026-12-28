"""Entrada do processo do login: não carrega a chave de assinatura."""

import os

from django.core.wsgi import get_wsgi_application

# Atribuído, e não `setdefault`: a variável do ambiente não pode devolver as rotas do token.
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_login"

application = get_wsgi_application()

from apps.entitlements.keys import get_issuer  # noqa: E402

get_issuer()
