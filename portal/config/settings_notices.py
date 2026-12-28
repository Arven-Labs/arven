"""Configuração do comando que envia os avisos: só ele recebe a senha do SMTP."""

from config.settings import *  # noqa: F403
from config.settings import _env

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
