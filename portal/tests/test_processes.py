"""Os dois processos do portal: o do login não tem a chave de assinatura (ADR 0016, item 2).

Cada entrada sobe num processo Python novo, como no contêiner: o `django.setup()` é um só.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from config import urls, urls_login, urls_token

PORTAL = Path(__file__).resolve().parent.parent
KEY_VARIABLES = [
    "ARVEN_PORTAL_SIGNING_KEY_FILE",
    "ARVEN_PORTAL_KID",
    "ARVEN_PORTAL_ISS",
    "ARVEN_PORTAL_AUD",
]
# Escritas por extenso: rota nova obriga a escolher o processo dela.
LOGIN_ROUTES = [
    "",
    "login",
    "login/callback",
    "logout",
    "devices",
    "devices/disconnect-all",
    "oauth/authorize",
]
TOKEN_ROUTES = ["oauth/token", "oauth/revoke"]
# Faz um pedido por caminho (o Django só importa as rotas no primeiro) e conta as chaves lidas.
PROBE = """
import importlib, sys
from wsgiref.util import setup_testing_defaults

application = importlib.import_module(sys.argv[1]).application
for path in sys.argv[3:]:
    environ = {"PATH_INFO": path, "HTTP_HOST": sys.argv[2]}
    setup_testing_defaults(environ)
    seen = []
    b"".join(application(environ, lambda status, headers: seen.append(status)))
    print(path, seen[0].split()[0])
from apps.entitlements.keys import get_issuer

print("chaves", get_issuer.cache_info().currsize)
"""


def patterns(module):
    return [str(route.pattern) for route in module.urlpatterns]


def without_key():
    env = {name: value for name, value in os.environ.items() if name not in KEY_VARIABLES}
    # Uma entrada que só preencha a variável quando falta serviria todas as rotas.
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    return env


def with_key():
    env = dict(os.environ)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    return env


def serve(entry, env, routes):
    host = env["ARVEN_PORTAL_ALLOWED_HOSTS"].split(",")[0]
    paths = [f"/{route}" for route in routes]
    return subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", PROBE, entry, host, *paths],
        cwd=PORTAL,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def answers(result, routes):
    lines = result.stdout.splitlines()
    return [line for line in lines if line.split()[0] in {f"/{route}" for route in routes}]


@pytest.mark.parametrize(
    ("module", "expected"), [(urls_login, LOGIN_ROUTES), (urls_token, TOKEN_ROUTES)]
)
def test_each_process_lists_exactly_its_routes(module, expected):
    assert patterns(module) == expected


def test_the_full_list_is_the_two_lists():
    assert sorted(patterns(urls)) == sorted(patterns(urls_login) + patterns(urls_token))


def test_the_login_process_runs_without_the_key_and_has_no_token_routes():
    result = serve("config.wsgi_login", without_key(), TOKEN_ROUTES)

    assert result.returncode == 0, result.stderr
    assert answers(result, TOKEN_ROUTES) == ["/oauth/token 404", "/oauth/revoke 404"]
    assert "chaves 0" in result.stdout
    assert "signing key loaded" not in result.stderr


def test_the_login_process_refuses_to_start_with_the_key(signing_key):
    result = serve("config.wsgi_login", with_key(), [])

    assert result.returncode != 0
    assert "ARVEN_PORTAL_SIGNING_KEY_FILE" in result.stderr


def test_the_token_process_has_no_login_routes(signing_key):
    result = serve("config.wsgi_token", with_key(), LOGIN_ROUTES)

    assert result.returncode == 0, result.stderr
    assert answers(result, LOGIN_ROUTES) == [f"/{route} 404" for route in LOGIN_ROUTES]


def test_the_token_process_does_not_start_without_the_key():
    result = serve("config.wsgi_token", without_key(), [])

    assert result.returncode != 0
    assert "ARVEN_PORTAL_SIGNING_KEY_FILE" in result.stderr
