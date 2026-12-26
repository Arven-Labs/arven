"""`POST /oauth/revoke` (RFC 7009; ADR 0011, itens 8 a 10)."""

import json
import logging
import sys
import threading
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import psycopg
import pytest
from django.core.signals import got_request_exception
from django.db import connection, transaction
from django.utils import timezone
from django.views.debug import ExceptionReporter
from test_renewal import OTHER_TOKEN, TOKEN, _wait_for_a_blocked_lock
from test_token_endpoint import (
    DAY,
    FORM,
    LIMIT,
    answer,
    post,
    refused_with,
    subscriber,
    unavailable,
)

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.oauth.models import DeviceCredential
from apps.oauth.renewal import hash_token, revoke

URL = "/oauth/revoke"


def form(**changes):
    fields = {"token": TOKEN, "client_id": "anchor-desktop"} | changes
    return urlencode({name: value for name, value in fields.items() if value is not None})


def send(client, data=None, url=URL, **extra):
    return post(client, form() if data is None else data, url=url, **extra)


def done(response):
    # O corpo exato: qualquer texto a mais poderia dizer se a credencial existia.
    return (
        response.status_code == 200
        and response.content == b"{}"
        and response.headers.get("Content-Type") == "application/json"
        and response.headers.get("Cache-Control") == "no-store"
    )


def renews(client, token=TOKEN):
    data = urlencode(
        {"grant_type": "refresh_token", "refresh_token": token, "client_id": "anchor-desktop"}
    )
    return post(client, data).status_code == 200


def credential(account, token, device, **fields):
    return DeviceCredential.objects.create(
        account=account, device_id=device, token_hash=hash_token(token), **fields
    )


def revoked_at(row):
    row.refresh_from_db()
    return row.revoked_at


@pytest.mark.django_db
def test_the_credential_of_one_device_is_revoked(client, signing_key):
    row = subscriber()
    other = credential(row.account, OTHER_TOKEN, "b" * 32)

    response = send(client)

    assert done(response), answer(response)
    assert "Access-Control-Allow-Origin" not in response.headers
    assert revoked_at(row) is not None
    assert revoked_at(other) is None
    assert not renews(client)
    assert renews(client, OTHER_TOKEN)


@pytest.mark.django_db
def test_revoking_twice_keeps_the_first_date(client, signing_key):
    row = subscriber()
    assert done(send(client))
    first = revoked_at(row)
    assert first is not None

    response = send(client)

    assert done(response), answer(response)
    assert revoked_at(row) == first


@pytest.mark.django_db
def test_every_refresh_credential_gets_the_same_answer(client, signing_key):
    idle = subscriber()
    DeviceCredential.objects.filter(pk=idle.pk).update(last_used_at=timezone.now() - 100 * DAY)
    closed = subscriber(token="D" * 43, ends_in=-40 * DAY, device="d" * 32)
    lapsed = credential(Account.objects.create(), "E" * 43, "e" * 32)
    untouched = subscriber(token=OTHER_TOKEN, device="b" * 32)
    assert not BackupSubscription.objects.filter(account=lapsed.account).exists()

    wrong = []
    headers = {}
    for name, value in [
        ("desconhecida", "C" * 43),
        ("curta", "curta"),
        ("um ponto", "a.b"),
        ("três pontos", "a.b.c.d"),
        ("não ASCII", "ç" * 43),
        ("parada há 100 dias", TOKEN),
        ("conta encerrada", "D" * 43),
        ("sem assinatura", "E" * 43),
    ]:
        response = send(client, form(token=value))
        headers[name] = dict(response.headers)
        if not done(response):
            wrong.append((name, response.status_code, response.content))

    assert not wrong, wrong
    # A mesma resposta, cabeçalho por cabeçalho, para a que existe e para a que não existe.
    assert [name for name, got in headers.items() if got != headers["desconhecida"]] == []
    assert [row for row in (idle, closed, lapsed) if revoked_at(row) is None] == []
    assert revoked_at(untouched) is None


@pytest.mark.django_db
def test_the_token_type_hint_is_ignored(client, signing_key):
    wrong = []
    for index, hint in enumerate(["refresh_token", "access_token", "inventado", ""]):
        token = str(index) * 43
        row = subscriber(token=token, device=str(index) * 32)
        response = send(client, form(token=token, token_type_hint=hint))
        if not done(response) or revoked_at(row) is None:
            wrong.append((hint, answer(response), row.revoked_at))

    assert not wrong, wrong


@pytest.mark.django_db
def test_an_access_token_cannot_be_revoked(client, signing_key):
    row = subscriber()
    data = urlencode(
        {"grant_type": "refresh_token", "refresh_token": TOKEN, "client_id": "anchor-desktop"}
    )
    access_token = json.loads(post(client, data).content)["access_token"]

    wrong = []
    for hint in (None, "access_token", "refresh_token"):
        response = send(client, form(token=access_token, token_type_hint=hint))
        if not refused_with(response, 400, "unsupported_token_type"):
            wrong.append((hint, answer(response)))

    assert not wrong, wrong
    assert revoked_at(row) is None


@pytest.mark.django_db
def test_only_the_fixed_public_client_may_revoke(client, signing_key):
    row = subscriber()
    basic = "Basic YW5jaG9yLWRlc2t0b3A6eA=="  # anchor-desktop:x

    wrong = []
    for name, data, extra, status in [
        ("outro client_id", form(client_id="outro"), {}, 400),
        ("sem client_id", form(client_id=None), {}, 400),
        ("com client_secret", form(client_secret="x"), {}, 400),  # noqa: S106 - não é segredo
        ("com Authorization", form(), {"HTTP_AUTHORIZATION": basic}, 401),
    ]:
        response = send(client, data, **extra)
        if not refused_with(response, status, "invalid_client"):
            wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert revoked_at(row) is None
    assert done(send(client))


@pytest.mark.django_db
def test_a_malformed_revocation_is_refused(client, signing_key):
    row = subscriber()
    valid = form()
    fields = {"token": TOKEN, "client_id": "anchor-desktop"}
    padding = "&pad=" + "a" * (LIMIT - len(valid) - len("&pad="))
    cases = [
        ("sem token", {"data": form(token=None)}),
        ("token vazio", {"data": form(token="")}),
        ("grant_type no lugar do token", {"data": form(token=None, grant_type="refresh_token")}),
        ("token repetido", {"data": valid + "&token=" + TOKEN}),
        ("client_id repetido", {"data": valid + "&client_id=anchor-desktop"}),
        ("content-length enorme", {"CONTENT_LENGTH": "9" * 5000}),
        ("grande demais", {"data": valid + padding + "a"}),
        ("campos demais", {"data": valid + "".join(f"&p{i}=1" for i in range(19))}),
        ("só na URL", {"url": f"{URL}?{valid}", "data": ""}),
        ("query qualquer", {"url": URL + "?x=1"}),
        ("JSON", {"data": json.dumps(fields), "content_type": "application/json"}),
        ("charset latin-1", {"content_type": FORM + "; charset=latin-1"}),
    ]

    wrong = []
    for name, request in cases:
        response = send(client, **request)
        if not refused_with(response, 400, "invalid_request"):
            wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert revoked_at(row) is None
    assert done(send(client, valid + padding))


@pytest.mark.django_db
def test_nothing_is_revoked_over_the_wrong_method_or_channel(client, signing_key, caplog):
    row = subscriber()

    response = client.get(URL, secure=True)
    assert (response.status_code, response.headers.get("Allow")) == (405, "POST")
    response = send(client, secure=False)
    assert unavailable(response), answer(response)
    response = send(client, HTTP_HOST="outro.example")
    assert unavailable(response), answer(response)

    assert revoked_at(row) is None
    assert "revoke refused: no https" in caplog.text
    assert "revoke refused: invalid Host" in caplog.text


@pytest.mark.django_db(transaction=True)
def test_a_revocation_that_times_out_answers_503(client, signing_key, monkeypatch, caplog):
    row = subscriber()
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
            response = send(client)
            connection.close()
        holder.rollback()

    assert unavailable(response), answer(response)
    assert "database failure on revoke" in caplog.text and "25P04" in caplog.text
    assert revoked_at(row) is None


@pytest.mark.django_db(transaction=True)
def test_a_revocation_waits_for_a_renewal_in_flight():
    row = subscriber()
    renewed_at = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
    requested_at = renewed_at + timedelta(seconds=1)
    failures = []

    def run():
        try:
            revoke(TOKEN, requested_at)
        except Exception as error:  # noqa: BLE001 - a falha vai para a asserção
            failures.append(repr(error))
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        DeviceCredential.objects.filter(pk=row.pk).update(last_used_at=renewed_at)
        thread.start()
        blocked = _wait_for_a_blocked_lock(3)
    thread.join(10)

    assert blocked, f"a revogação não esperou a renovação; {failures}"
    assert not failures
    row.refresh_from_db()
    assert (row.revoked_at, row.last_used_at) == (requested_at, renewed_at)


@pytest.mark.django_db
def test_a_revocation_does_not_write_the_credential_to_the_logs(client, signing_key, caplog):
    subscriber()
    caplog.set_level(logging.DEBUG)
    logging.getLogger("controle").debug("captura ligada")

    assert done(send(client))
    send(client, form(token="C" * 43))
    send(client, form(client_id="outro", token=OTHER_TOKEN))

    logged = caplog.text + "\n".join(record.getMessage() for record in caplog.records)
    assert "captura ligada" in logged
    assert [value for value in (TOKEN, OTHER_TOKEN, "C" * 43) if value in logged] == []


@pytest.mark.django_db
def test_an_error_report_of_the_revocation_carries_no_credential(
    client, signing_key, monkeypatch, caplog
):
    subscriber()
    caplog.set_level(logging.DEBUG)
    reports = []

    def capture(sender, request, **_):
        reporter = ExceptionReporter(request, *sys.exc_info())
        # Só o relatório em HTML imprime as variáveis locais.
        reports.append(reporter.get_traceback_text() + reporter.get_traceback_html())

    def boom(token, now):
        raise RuntimeError("falha inesperada")

    # Dentro de `revoke`, onde a credencial ainda está nas variáveis da pilha.
    monkeypatch.setattr("apps.oauth.server.revoke", boom)
    client.raise_request_exception = False
    got_request_exception.connect(capture)
    try:
        response = send(client)
    finally:
        got_request_exception.disconnect(capture)

    assert response.status_code == 500
    [report] = reports
    assert "falha inesperada" in report and "client_id" in report
    assert TOKEN not in report
    assert "falha inesperada" in caplog.text
    assert TOKEN not in caplog.text
