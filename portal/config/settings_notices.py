"""Configuração do comando que envia os avisos: só ele recebe a senha do SMTP."""

import os
import re

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F403
from config.settings import _env

# Este processo fala com um servidor de fora: não pode ter a chave.
if "ARVEN_PORTAL_SIGNING_KEY_FILE" in os.environ:
    raise ImproperlyConfigured("ARVEN_PORTAL_SIGNING_KEY_FILE must not be set to send notices")
# Nem o segredo que lê os eventos das contas.
if "ARVEN_PORTAL_EVENTS_CLIENT_SECRET_" in os.environ:
    raise ImproperlyConfigured("ARVEN_PORTAL_EVENTS_CLIENT_SECRET must not be set to send notices")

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
            "timeout": 60,
        },
    }
}
_SENDER = _env("ARVEN_PORTAL_MAIL_FROM")
# Só o endereço; o nome é fixo. Um remetente que o Django recuse falha em todos os envios, e
# pareceria defeito do endereço de cada pessoa.
_ATOM = r"[A-Za-z0-9_%+-]+"
if not re.fullmatch(rf"{_ATOM}(\.{_ATOM})*@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", _SENDER):
    raise ImproperlyConfigured("ARVEN_PORTAL_MAIL_FROM must be a plain e-mail address")
DEFAULT_FROM_EMAIL = f"Arven <{_SENDER}>"
