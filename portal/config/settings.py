"""Configuração do portal. Segredos e banco vêm do ambiente, sem valor padrão."""

import os

from django.core.exceptions import ImproperlyConfigured
from psycopg import IsolationLevel


def _env(name):
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(f"missing environment variable {name}")
    return value


DEBUG = False
SECRET_KEY = _env("ARVEN_PORTAL_SECRET_KEY")

# Sem admin, auth nem sessões: nenhuma tela existe ainda.
INSTALLED_APPS = ["apps.accounts", "apps.entitlements", "apps.oauth"]
MIDDLEWARE = []
ROOT_URLCONF = "config.urls"

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# O anchor desiste do portal em 20 s. `statement_timeout` vale por comando e a renovação faz
# três: quem limita a transação é o `transaction_timeout` (PostgreSQL 17 ou mais novo).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _env("ARVEN_PORTAL_DB_NAME"),
        "USER": _env("ARVEN_PORTAL_DB_USER"),
        "PASSWORD": _env("ARVEN_PORTAL_DB_PASSWORD"),
        "HOST": _env("ARVEN_PORTAL_DB_HOST"),
        "PORT": _env("ARVEN_PORTAL_DB_PORT"),
        "OPTIONS": {
            "connect_timeout": 5,
            "options": (
                "-c statement_timeout=10000 -c lock_timeout=5000 -c transaction_timeout=12000"
            ),
            "isolation_level": IsolationLevel.READ_COMMITTED,
        },
    }
}
