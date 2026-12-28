"""Esqueleto: a entrada de hoje, com outro nome."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_login")

application = get_wsgi_application()

from apps.entitlements.keys import get_issuer  # noqa: E402 - depois do `django.setup()`

get_issuer()
