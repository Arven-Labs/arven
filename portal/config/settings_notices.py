"""Configuração do comando que envia os avisos: só ele recebe a senha do SMTP."""

import os

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F403
from config.settings import _env

# Este processo fala com um servidor de fora: não pode ter a chave.
if "ARVEN_PORTAL_SIGNING_KEY_FILE" in os.environ:
    raise ImproperlyConfigured("ARVEN_PORTAL_SIGNING_KEY_FILE must not be set to send notices")

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": _env("ARVEN_PORTAL_SMTP_HOST"),
            "port": int(_env("ARVEN_PORTAL_SMTP_PORT")),
            "username": _env("ARVEN_PORTAL_SMTP_USER"),
            "password": _env("ARVEN_PORTAL_SMTP_PASSWORD"),
            # STARTTLS: o Django confere o certificado, e o envio falha se o servidor não o oferece.
            "use_tls": True,
            # Por operação de rede. Curto demais, um servidor lento contaria como falha e o aviso
            # sairia de novo.
            "timeout": 30,
        },
    }
}
DEFAULT_FROM_EMAIL = _env("ARVEN_PORTAL_MAIL_FROM")
