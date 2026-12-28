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
# Faz um pedido por caminho: o Django só importa as rotas no primeiro.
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
"""
# Os três módulos de configuração só podem diferir na lista de rotas.
COMPARE = """
import config.settings as base
import config.settings_login as login
import config.settings_token as token


def values(module):
    return {name: repr(value) for name, value in vars(module).items() if name.isupper()}


for module in (login, token):
    other, mine = values(base), values(module)
    print(sorted(name for name in other.keys() | mine.keys() if other.get(name) != mine.get(name)))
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


def statuses(result):
    return dict(line.split() for line in result.stdout.splitlines())


def not_found(result):
    return sorted(path for path, status in statuses(result).items() if status == "404")


@pytest.mark.parametrize(
    ("module", "expected"), [(urls_login, LOGIN_ROUTES), (urls_token, TOKEN_ROUTES)]
)
def test_each_process_lists_exactly_its_routes(module, expected):
    assert sorted(patterns(module)) == sorted(expected)


def test_the_full_list_is_the_two_lists():
    assert sorted(patterns(urls)) == sorted(patterns(urls_login) + patterns(urls_token))


def test_the_login_process_runs_without_the_key_and_serves_only_its_routes():
    result = serve("config.wsgi_login", without_key(), LOGIN_ROUTES + TOKEN_ROUTES)

    assert result.returncode == 0, result.stderr
    assert len(statuses(result)) == len(LOGIN_ROUTES + TOKEN_ROUTES)
    assert not_found(result) == sorted(f"/{route}" for route in TOKEN_ROUTES)


# Só a variável do arquivo, apontada para o nada ou vazia: é ela, sozinha, que recusa.
@pytest.mark.parametrize("value", ["/run/secrets/chave", ""])
def test_the_login_process_refuses_to_start_with_the_key_variable(value):
    env = without_key() | {"ARVEN_PORTAL_SIGNING_KEY_FILE": value}

    result = serve("config.wsgi_login", env, [])

    assert result.returncode != 0
    assert "ARVEN_PORTAL_SIGNING_KEY_FILE must not be set in the login process" in result.stderr


def test_the_token_process_serves_only_its_routes(signing_key):
    result = serve("config.wsgi_token", with_key(), LOGIN_ROUTES + TOKEN_ROUTES)

    assert result.returncode == 0, result.stderr
    assert len(statuses(result)) == len(LOGIN_ROUTES + TOKEN_ROUTES)
    assert not_found(result) == sorted(f"/{route}" for route in LOGIN_ROUTES)


def test_the_processes_differ_from_the_tested_settings_only_in_the_routes():
    result = subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", COMPARE],
        cwd=PORTAL,
        env=without_key(),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["['ROOT_URLCONF']", "['ROOT_URLCONF']"]


def test_the_token_process_does_not_start_without_the_key():
    result = serve("config.wsgi_token", without_key(), [])

    assert result.returncode != 0
    assert "ARVEN_PORTAL_SIGNING_KEY_FILE" in result.stderr
