"""Entrada do processo do login: não carrega a chave de assinatura."""

import os

from django.core.wsgi import get_wsgi_application

# Atribuído, e não `setdefault`: a variável do ambiente não pode devolver as rotas do token.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_login")

application = get_wsgi_application()
