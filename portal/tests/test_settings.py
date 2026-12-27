import os
import subprocess
import sys
from pathlib import Path

PORTAL = Path(__file__).resolve().parent.parent

REQUIRED = [
    "ARVEN_PORTAL_SECRET_KEY",
    "ARVEN_PORTAL_DB_NAME",
    "ARVEN_PORTAL_DB_USER",
    "ARVEN_PORTAL_DB_PASSWORD",
    "ARVEN_PORTAL_DB_HOST",
    "ARVEN_PORTAL_DB_PORT",
    "ARVEN_PORTAL_ALLOWED_HOSTS",
    "ARVEN_PORTAL_OIDC_ISSUER",
    "ARVEN_PORTAL_OIDC_CLIENT_ID",
    "ARVEN_PORTAL_OIDC_CLIENT_SECRET",
    "ARVEN_PORTAL_ORIGIN",
]


def load_settings(env, code="import config.settings"):
    return subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", code],
        cwd=PORTAL,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_portal_does_not_start_without_each_required_variable():
    env = {**os.environ, **{name: os.environ.get(name, "1") for name in REQUIRED}}
    assert load_settings(env).returncode == 0

    wrong = []
    for name in REQUIRED:
        result = load_settings({key: value for key, value in env.items() if key != name})
        if result.returncode == 0 or f"missing environment variable {name}" not in result.stderr:
            wrong.append(name)

    assert not wrong, wrong


def complete_env():
    return {**os.environ, **{name: os.environ.get(name, "1") for name in REQUIRED}}


def test_the_portal_does_not_start_with_the_insecure_transport_switch():
    wrong = []
    # Só a presença já é recusada: o Authlib aceita `http` com qualquer valor não vazio.
    for value in ["1", "0", ""]:
        result = load_settings({**complete_env(), "AUTHLIB_INSECURE_TRANSPORT": value})
        if result.returncode == 0 or "AUTHLIB_INSECURE_TRANSPORT" not in result.stderr:
            wrong.append(repr(value))

    assert not wrong, wrong


def test_the_allowed_hosts_are_listed_one_by_one():
    code = "from config import settings; print(settings.ALLOWED_HOSTS)"
    env = {**complete_env(), "ARVEN_PORTAL_ORIGIN": "https://a.example"}

    result = load_settings({**env, "ARVEN_PORTAL_ALLOWED_HOSTS": "a.example, b.example"}, code)
    assert result.stdout.strip() == "['a.example', 'b.example']", result.stderr

    wrong = []
    for value in ["*", "a.example,*", "a.example,", " ", ".example", "a.example, .example"]:
        result = load_settings({**env, "ARVEN_PORTAL_ALLOWED_HOSTS": value}, code)
        if result.returncode == 0 or "ARVEN_PORTAL_ALLOWED_HOSTS" not in result.stderr:
            wrong.append(repr(value))

    assert not wrong, wrong


def test_the_proxy_header_is_trusted_only_when_configured():
    code = "from config import settings; print(getattr(settings, 'SECURE_PROXY_SSL_HEADER', None))"
    env = complete_env()
    env.pop("ARVEN_PORTAL_BEHIND_TLS_PROXY", None)
    assert load_settings(env, code).stdout.strip() == "None"

    result = load_settings({**env, "ARVEN_PORTAL_BEHIND_TLS_PROXY": "1"}, code)
    assert result.stdout.strip() == "('HTTP_X_FORWARDED_PROTO', 'https')", result.stderr

    for value in ["0", "true", "yes"]:
        result = load_settings({**env, "ARVEN_PORTAL_BEHIND_TLS_PROXY": value}, code)
        assert result.returncode != 0, value


def test_the_portal_does_not_start_with_an_unusable_issuer_or_origin():
    env = complete_env()
    assert load_settings(env).returncode == 0

    wrong = []
    for name, value in [
        ("ARVEN_PORTAL_OIDC_ISSUER", "http://idp.invalid"),
        ("ARVEN_PORTAL_OIDC_ISSUER", "https://127.0.0.1:8443"),
        ("ARVEN_PORTAL_ORIGIN", "http://conta.invalid"),
        ("ARVEN_PORTAL_ORIGIN", "https://conta.invalid/portal"),
        # Fora dos hosts aceitos, toda volta do emissor daria 503.
        ("ARVEN_PORTAL_ORIGIN", "https://outro.invalid"),
    ]:
        result = load_settings({**env, name: value})
        if result.returncode == 0 or name not in result.stderr:
            wrong.append((name, value))

    assert not wrong, wrong
