"""Entrada do processo do token: o único que carrega a chave de assinatura."""

import os

from django.core.wsgi import get_wsgi_application

# Atribuído, e não `setdefault`: a variável do ambiente não pode devolver as rotas do login.
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_token"

application = get_wsgi_application()
