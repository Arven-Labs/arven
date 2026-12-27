"""`POST /oauth/token`, renovação (ADR 0011, itens 5, 9 e 10)."""

import json
import logging
import sys
from datetime import timedelta
from urllib.parse import urlencode

import jwt
import psycopg
import pytest
from conftest import AUD, ISS, KID
from django.core.signals import got_request_exception
from django.db import connection
from django.utils import timezone
from django.views.debug import ExceptionReporter
from test_renewal import OTHER_TOKEN, QUOTA, TOKEN

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.oauth.models import DeviceCredential
from apps.oauth.renewal import hash_token

URL = "/oauth/token"
FORM = "application/x-www-form-urlencoded"
DAY = timedelta(days=1)
LIMIT = 8192


def subscriber(token=TOKEN, ends_in=None, device="a" * 32):
    """Devolve a linha da credencial. `ends_in` é o fim da assinatura em relação a agora."""
    now = timezone.now()
    account = Account.objects.create()
    BackupSubscription.objects.create(
        account=account,
        started_at=now - 60 * DAY,
        ends_at=None if ends_in is None else now + ends_in,
        quota_bytes=QUOTA,
    )
    return DeviceCredential.objects.create(
        account=account,
        device_id=device,
        token_hash=hash_token(token),
        last_used_at=now - DAY,
    )


def unused(row):
    before = row.last_used_at
    row.refresh_from_db()
    return row.last_used_at == before


def form(**changes):
    fields = {"grant_type": "refresh_token", "refresh_token": TOKEN, "client_id": "anchor-desktop"}
    fields |= changes
    return urlencode({name: value for name, value in fields.items() if value is not None})


def post(client, data=None, url=URL, content_type=FORM, secure=True, **extra):
    data = form() if data is None else data
    return client.post(url, data=data, content_type=content_type, secure=secure, **extra)


def answer(response):
    """(status, corpo), com o corpo vazio quando não é JSON."""
    try:
        return response.status_code, json.loads(response.content)
    except ValueError:
        return response.status_code, {}


def refused_with(response, status, error):
    got, body = answer(response)
    return (
        got == status
        and body == {"error": error}
        and response.headers.get("Cache-Control") == "no-store"
        and response.headers.get("Content-Type") == "application/json"
    )


def claims(token, key):
    return jwt.decode(token, key.public_key(), algorithms=["EdDSA"], audience=AUD, issuer=ISS)


@pytest.mark.django_db
def test_a_valid_request_gets_a_verifiable_token(client, signing_key):
    row = subscriber()
    before = row.last_used_at

    response = post(client)

    status, body = answer(response)
    assert status == 200, body
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert (body["token_type"], body["expires_in"]) == ("Bearer", 3540)
    assert jwt.get_unverified_header(body["access_token"])["kid"] == KID
    got = claims(body["access_token"], signing_key)
    assert (got["sub"], got["scope"], got["cota"]) == (str(row.account_id), "backup:rw", QUOTA)
    assert got["exp"] - got["iat"] == 3540
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"
    assert "Access-Control-Allow-Origin" not in response.headers
    row.refresh_from_db()
    assert row.last_used_at > before


@pytest.mark.django_db
def test_the_scope_of_the_request_never_raises_what_the_account_has(client, signing_key):
    subscriber(ends_in=-DAY)
    closed = subscriber(token=OTHER_TOKEN, ends_in=-40 * DAY)

    status, body = answer(post(client))
    assert status == 200, body
    got = claims(body["access_token"], signing_key)
    assert (got["scope"], got["cota"]) == ("backup:ro", 0)

    assert refused_with(post(client, form(scope="backup:rw")), 400, "invalid_scope")
    assert refused_with(post(client, form(scope="backup:ro backup:rw")), 400, "invalid_scope")
    assert answer(post(client, form(scope="backup:ro")))[0] == 200

    for scope in (None, "backup:rw"):
        response = post(client, form(refresh_token=OTHER_TOKEN, scope=scope))
        assert refused_with(response, 400, "account_closed"), answer(response)
    closed.refresh_from_db()
    assert closed.revoked_at is None


@pytest.mark.django_db
def test_an_active_account_cannot_ask_for_a_smaller_scope(client, signing_key):
    subscriber()

    assert refused_with(post(client, form(scope="backup:ro")), 400, "invalid_scope")
    assert answer(post(client, form(scope="backup:rw")))[0] == 200


@pytest.mark.django_db
def test_a_credential_that_does_not_renew_gets_invalid_grant(client, signing_key):
    row = subscriber()
    assert post(client).status_code == 200

    wrong = []
    for name, value in [("desconhecida", OTHER_TOKEN), ("mal formada", "curta"), ("vazia", "")]:
        response = post(client, form(refresh_token=value))
        if not refused_with(response, 400, "invalid_grant"):
            wrong.append((name, answer(response)))
    DeviceCredential.objects.filter(pk=row.pk).update(revoked_at=timezone.now())
    response = post(client)
    if not refused_with(response, 400, "invalid_grant"):
        wrong.append(("revogada", answer(response)))

    assert not wrong, wrong


@pytest.mark.django_db
def test_only_the_fixed_public_client_is_served(client, signing_key):
    row = subscriber()
    basic = "Basic YW5jaG9yLWRlc2t0b3A6eA=="  # anchor-desktop:x

    wrong = []
    for name, data, extra, status in [
        ("outro client_id", form(client_id="outro"), {}, 400),
        ("sem client_id", form(client_id=None), {}, 400),
        ("com client_secret", form(client_secret="x"), {}, 400),  # noqa: S106 - não é segredo
        ("com Authorization", form(), {"HTTP_AUTHORIZATION": basic}, 401),
        ("com Bearer", form(), {"HTTP_AUTHORIZATION": "Bearer x"}, 401),
    ]:
        response = post(client, data, **extra)
        if not refused_with(response, status, "invalid_client"):
            wrong.append((name, answer(response)))
        elif status == 401 and not response.headers.get("WWW-Authenticate"):
            wrong.append((name, "401 sem WWW-Authenticate"))

    assert not wrong, wrong
    assert unused(row)
    assert post(client).status_code == 200


@pytest.mark.django_db
def test_other_grant_types_are_not_supported(client, signing_key):
    row = subscriber()

    wrong = []
    for grant_type in ["password", "implicit", "client_credentials", "Refresh_token"]:
        response = post(client, form(grant_type=grant_type))
        if not refused_with(response, 400, "unsupported_grant_type"):
            wrong.append((grant_type, answer(response)))

    assert not wrong, wrong
    assert unused(row)


@pytest.mark.django_db
def test_a_malformed_request_is_refused_before_the_credential_is_looked_at(client, signing_key):
    row = subscriber()
    valid = form()
    fields = {"grant_type": "refresh_token", "refresh_token": TOKEN, "client_id": "anchor-desktop"}
    padding = "&pad=" + "a" * (LIMIT - len(valid) - len("&pad="))
    cases = [
        ("sem grant_type", {"data": form(grant_type=None)}),
        ("grant_type vazio", {"data": form(grant_type="")}),
        ("sem refresh_token", {"data": form(refresh_token=None)}),
        ("grant_type repetido", {"data": valid + "&grant_type=refresh_token"}),
        ("refresh_token repetido", {"data": valid + "&refresh_token=" + TOKEN}),
        ("client_id repetido", {"data": valid + "&client_id=anchor-desktop"}),
        ("desconhecido repetido", {"data": valid + "&x=1&x=1"}),
        ("campos demais", {"data": valid + "".join(f"&p{i}=1" for i in range(18))}),
        ("content-length enorme", {"CONTENT_LENGTH": "9" * 5000}),
        ("utf-8 inválido", {"data": form(refresh_token=None) + "&refresh_token=%ff"}),
        ("bytes crus", {"data": valid.encode() + b"&x=\xff"}),
        ("grande demais", {"data": valid + padding + "a"}),
        ("na URL e no corpo", {"url": URL + "?grant_type=refresh_token"}),
        ("só na URL", {"url": f"{URL}?{valid}", "data": ""}),
        ("query qualquer", {"url": URL + "?x=1"}),
        ("JSON", {"data": json.dumps(fields), "content_type": "application/json"}),
        ("text/plain", {"content_type": "text/plain"}),
        ("charset latin-1", {"content_type": FORM + "; charset=latin-1"}),
    ]

    wrong = []
    for name, request in cases:
        response = post(client, **request)
        if not refused_with(response, 400, "invalid_request"):
            wrong.append((name, answer(response)))
    response = client.post(URL, data=fields, secure=True)  # multipart
    if not refused_with(response, 400, "invalid_request"):
        wrong.append(("multipart", answer(response)))

    assert not wrong, wrong
    assert unused(row)
    # Controles: os limites exatos (bytes e 20 campos) e o charset escrito passam.
    assert post(client, valid + padding).status_code == 200
    assert post(client, valid + "".join(f"&p{i}=1" for i in range(17))).status_code == 200
    assert post(client, content_type=FORM + "; charset=UTF-8").status_code == 200


@pytest.mark.django_db
def test_only_post_is_allowed(client, signing_key):
    row = subscriber()

    wrong = []
    for method in [client.get, client.put, client.delete, client.options]:
        response = method(URL, secure=True)
        if response.status_code != 405 or response.headers.get("Allow") != "POST":
            wrong.append((response.request["REQUEST_METHOD"], response.status_code))
        elif response.headers.get("Cache-Control") != "no-store":
            wrong.append((response.request["REQUEST_METHOD"], "sem no-store"))

    assert not wrong, wrong
    assert unused(row)


@pytest.mark.django_db
def test_nothing_is_issued_over_plain_http(client, signing_key, settings, caplog):
    row = subscriber()
    settings.ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]

    wrong = []
    for name, extra in [
        ("http", {}),
        # O Authlib sozinho aceitaria estes dois como seguros.
        ("localhost", {"HTTP_HOST": "localhost"}),
        ("127.0.0.1", {"HTTP_HOST": "127.0.0.1"}),
        ("cabeçalho sem proxy configurado", {"HTTP_X_FORWARDED_PROTO": "https"}),
    ]:
        response = post(client, secure=False, **extra)
        # É defeito de configuração do portal: o anchor não pode ler como recusa da conta.
        if not unavailable(response):
            wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert unused(row)
    assert "ARVEN_PORTAL_BEHIND_TLS_PROXY" in caplog.text

    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Atrás do proxy o endereço do cliente vem no `X-Forwarded-For` (limite de taxa).
    response = post(
        client, secure=False, HTTP_X_FORWARDED_PROTO="https", HTTP_X_FORWARDED_FOR="203.0.113.7"
    )
    assert response.status_code == 200


def unavailable(response):
    return (
        refused_with(response, 503, "temporarily_unavailable")
        and response.headers.get("Retry-After") == "30"
    )


@pytest.mark.django_db
def test_a_host_that_is_not_allowed_is_a_portal_failure(client, signing_key, caplog):
    row = subscriber()

    response = post(client, HTTP_HOST="outro.example")

    assert unavailable(response), answer(response)
    assert "ARVEN_PORTAL_ALLOWED_HOSTS" in caplog.text
    assert unused(row)


@pytest.mark.django_db(transaction=True)
def test_a_database_that_is_down_answers_503(client, signing_key, monkeypatch):
    subscriber()
    assert post(client).status_code == 200

    with monkeypatch.context() as patch:
        connection.close()
        patch.setitem(connection.settings_dict, "PORT", "1")
        response = post(client)
        connection.close()

    assert unavailable(response), answer(response)


@pytest.mark.django_db(transaction=True)
def test_a_transaction_that_times_out_answers_503(client, signing_key, monkeypatch, caplog):
    """O `transaction_timeout` chega como `InternalError`, não como `OperationalError`."""
    subscriber()
    assert post(client).status_code == 200
    database = connection.settings_dict

    with psycopg.connect(
        dbname=database["NAME"],
        user=database["USER"],
        password=database["PASSWORD"],
        host=database["HOST"],
        port=database["PORT"],
    ) as holder:
        holder.execute("SELECT 1 FROM oauth_devicecredential FOR UPDATE")
        with monkeypatch.context() as patch:
            connection.close()
            patch.setitem(database["OPTIONS"], "options", "-c transaction_timeout=500")
            response = post(client)
            connection.close()
        holder.rollback()

    assert unavailable(response), answer(response)
    assert "25P04" in caplog.text


@pytest.mark.django_db
def test_neither_the_credential_nor_the_token_reaches_the_logs(client, signing_key, caplog):
    subscriber()
    subscriber(token=OTHER_TOKEN, ends_in=-40 * DAY, device="b" * 32)
    caplog.set_level(logging.DEBUG)
    logging.getLogger("controle").debug("captura ligada")

    status, body = answer(post(client))
    assert status == 200, body
    post(client, form(refresh_token="C" * 43))
    post(client, form(refresh_token=OTHER_TOKEN))
    post(client, form(grant_type="password"))

    logged = caplog.text + "\n".join(record.getMessage() for record in caplog.records)
    assert "captura ligada" in logged
    signature = body["access_token"].split(".")[2]
    assert [value for value in (TOKEN, OTHER_TOKEN, "C" * 43, signature) if value in logged] == []


@pytest.mark.django_db
def test_an_unexpected_error_report_carries_no_credential(client, signing_key, monkeypatch, caplog):
    subscriber()
    caplog.set_level(logging.DEBUG)
    reports = []

    def capture(sender, request, **_):
        reporter = ExceptionReporter(request, *sys.exc_info())
        # Só o relatório em HTML imprime as variáveis locais.
        reports.append(reporter.get_traceback_text() + reporter.get_traceback_html())

    def boom(refresh_token, now):
        raise RuntimeError("falha inesperada")

    # Dentro de `renew`, onde a credencial ainda está nas variáveis da pilha.
    monkeypatch.setattr("apps.oauth.server.renew", boom)
    client.raise_request_exception = False
    got_request_exception.connect(capture)
    try:
        response = post(client)
    finally:
        got_request_exception.disconnect(capture)

    assert response.status_code == 500
    [report] = reports
    assert "falha inesperada" in report and "refresh_token" in report
    assert TOKEN not in report
    assert "falha inesperada" in caplog.text
    assert TOKEN not in caplog.text
