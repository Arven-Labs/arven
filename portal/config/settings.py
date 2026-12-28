"""Configuração do portal. Segredos e banco vêm do ambiente, sem valor padrão."""

import os
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from psycopg import IsolationLevel

from apps.accounts.issuer_url import invalid_origin_reason, invalid_url_reason


def _env(name):
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(f"missing environment variable {name}")
    return value


DEBUG = False
SECRET_KEY = _env("ARVEN_PORTAL_SECRET_KEY")

# Sem admin e sem `contrib.auth`: a conta é a nossa, e a senha mora no emissor OIDC.
INSTALLED_APPS = [
    "django.contrib.sessions",
    "apps.accounts",
    "apps.entitlements",
    "apps.oauth",
    "apps.throttle",
]
MIDDLEWARE = [
    # Primeiro, para ver também o 500 que nasce nos de baixo.
    "apps.accounts.pages.security_headers",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]

# `__Host-` exige `Secure`, `Path=/` e nenhum `Domain`: um subdomínio irmão não planta o cookie.
SESSION_COOKIE_NAME = "__Host-arven_session"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_NAME = "__Host-arven_csrf"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
CSRF_FAILURE_VIEW = "apps.oauth.authorize.csrf_failure"

# O portal como cliente OIDC (ADR 0012, item 3). A `redirect_uri` sai da origem configurada,
# nunca do cabeçalho Host.
OIDC_ISSUER = _env("ARVEN_PORTAL_OIDC_ISSUER")
OIDC_CLIENT_ID = _env("ARVEN_PORTAL_OIDC_CLIENT_ID")
OIDC_CLIENT_SECRET = _env("ARVEN_PORTAL_OIDC_CLIENT_SECRET")
PORTAL_ORIGIN = _env("ARVEN_PORTAL_ORIGIN")
if reason := invalid_url_reason(OIDC_ISSUER):
    raise ImproperlyConfigured(f"ARVEN_PORTAL_OIDC_ISSUER {reason}")
if reason := invalid_origin_reason(PORTAL_ORIGIN):
    raise ImproperlyConfigured(f"ARVEN_PORTAL_ORIGIN {reason}")

ROOT_URLCONF = "config.urls"
ALLOWED_HOSTS = [host.strip() for host in _env("ARVEN_PORTAL_ALLOWED_HOSTS").split(",")]
if any(host in ("", "*") or host.startswith(".") for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("ARVEN_PORTAL_ALLOWED_HOSTS must list each host, without wildcard")
# O cookie `__Host-` e a volta do emissor são de um host só: o da origem.
if urlsplit(PORTAL_ORIGIN).hostname not in {host.lower().strip("[]") for host in ALLOWED_HOSTS}:
    raise ImproperlyConfigured("ARVEN_PORTAL_ORIGIN host is not in ARVEN_PORTAL_ALLOWED_HOSTS")

# O Authlib trata `http` como seguro se esta variável existir.
if "AUTHLIB_INSECURE_TRANSPORT" in os.environ:
    raise ImproperlyConfigured("AUTHLIB_INSECURE_TRANSPORT must not be set")

# Só com um proxy que termina o TLS e sobrescreve o cabeçalho: sem isso o cliente o forjaria.
# O mesmo proxy tem de acrescentar o endereço do cliente ao `X-Forwarded-For` (ou sobrescrevê-lo):
# o limite de taxa conta o último item. Se ele só repassar o do cliente, o limite por IP some. E tem
# de ser um salto só: com uma CDN ou um balanceador na frente dele, o último item é o
# intermediário, e todos os assinantes dividem um balde.
_behind_tls_proxy = os.environ.get("ARVEN_PORTAL_BEHIND_TLS_PROXY")
if _behind_tls_proxy == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
elif _behind_tls_proxy is not None:
    raise ImproperlyConfigured("ARVEN_PORTAL_BEHIND_TLS_PROXY must be 1 or unset")

# O Authlib grava o token emitido em DEBUG. O `django` fica sem `mail_admins`, e com saída no
# terminal para um erro inesperado não sumir com `DEBUG=False`.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "authlib": {"level": "WARNING"},
        "apps": {"handlers": ["console"], "level": "INFO"},
        "django": {"handlers": ["console"], "level": "INFO"},
        # O aviso dele cita o `Referer` inteiro, com query. A recusa é registrada por
        # `csrf_failure`, sem o motivo.
        "django.security.csrf": {"level": "ERROR"},
    },
}

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# O anchor desiste do portal em 20 s. `statement_timeout` vale por comando, e a renovação e a
# troca fazem vários: quem limita a transação é o `transaction_timeout` (PostgreSQL 17 ou mais
# novo). A troca ainda lê o code antes dela.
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
