"""`POST /oauth/token` com `grant_type=authorization_code` (ADR 0011, itens 4, 5, 6 e 9)."""

import logging
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from django.core.signals import got_request_exception
from django.db import connection, transaction
from django.utils import timezone
from django.views.debug import ExceptionReporter
from test_renewal import QUOTA
from test_token_endpoint import DAY, answer, claims, form, post, refused_with, unavailable

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.oauth.exchange import Denied, Issued, redeem
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import hash_token

# 43 caracteres; o challenge dele foi calculado com o `openssl` e o `basenc --base64url`.
VERIFIER = "VerifierVerifierVerifierVerifierVerifier-_1"
CHALLENGE = "iBZSNWBrVUkJA4eW9TZ1qFwZVFUbgG7DMuTRnMc8-PM"
CODE = "c0de" * 10 + "_-1"
OTHER_CODE = "D" * 43
REDIRECT = "http://127.0.0.1:49152/callback"
DEVICE = "a" * 32
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)


def account(ends_in=None, subscribed=True):
    row = Account.objects.create(email="pessoa@example.com")
    if subscribed:
        now = timezone.now()
        BackupSubscription.objects.create(
            account=row,
            started_at=now - 60 * DAY,
            ends_at=None if ends_in is None else now + ends_in,
            quota_bytes=QUOTA,
        )
    return row


def issued_code(owner, code=CODE, created_at=None, challenge=CHALLENGE):
    """O que o `authorize` vai gravar."""
    return AuthorizationCode.objects.create(
        code_hash=hash_token(code),
        account=owner,
        code_challenge=challenge,
        redirect_uri=REDIRECT,
        created_at=created_at or timezone.now(),
    )


def device(owner, number, used_at=None, device_id=None, revoked_at=None):
    return DeviceCredential.objects.create(
        account=owner,
        device_id=device_id or f"{number:032x}",
        token_hash=hash_token(f"{number:043d}"),
        last_used_at=used_at or timezone.now() - DAY,
        revoked_at=revoked_at,
    )


def exchange_form(**changes):
    fields = {
        "grant_type": "authorization_code",
        "refresh_token": None,
        "code": CODE,
        "code_verifier": VERIFIER,
        "redirect_uri": REDIRECT,
        "device_id": DEVICE,
    }
    return form(**(fields | changes))


def exchange(client, **changes):
    return post(client, exchange_form(**changes))


def live(owner):
    return DeviceCredential.objects.filter(account=owner, revoked_at__isnull=True)


def used(row):
    row.refresh_from_db()
    return row.used_at is not None


def granted(response):
    status, body = answer(response)
    assert status == 200, body
    return body


@pytest.mark.django_db
def test_a_valid_code_is_exchanged_for_a_credential(client, signing_key):
    owner = account()
    code = issued_code(owner)

    response = exchange(client)

    body = granted(response)
    assert set(body) == {"access_token", "token_type", "expires_in", "refresh_token", "account_id"}
    assert body["account_id"] == str(owner.id)
    assert (body["token_type"], body["expires_in"]) == ("Bearer", 3540)
    got = claims(body["access_token"], signing_key)
    assert (got["sub"], got["scope"], got["cota"]) == (str(owner.id), "backup:rw", QUOTA)
    assert response.headers["Cache-Control"] == "no-store"
    credential = body["refresh_token"]
    assert len(credential) == 43
    [row] = live(owner)
    assert (row.device_id, row.token_hash) == (DEVICE, hash_token(credential))
    code.refresh_from_db()
    assert code.used_at is not None
    assert code.credential_id == row.pk
    renewed = post(client, form(refresh_token=credential))
    assert renewed.status_code == 200, answer(renewed)


@pytest.mark.django_db
def test_a_wrong_proof_does_not_consume_the_code(client, signing_key):
    owner = account()
    code = issued_code(owner)

    wrong = []
    for name, changes, error in [
        ("outro verifier", {"code_verifier": "x" * 43}, "invalid_grant"),
        ("outra porta", {"redirect_uri": "http://127.0.0.1:49153/callback"}, "invalid_grant"),
        ("outro client_id", {"client_id": "outro"}, "invalid_client"),
    ]:
        response = exchange(client, **changes)
        if not refused_with(response, 400, error):
            wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert not used(code)
    assert not live(owner)
    granted(exchange(client))


@pytest.mark.django_db
def test_a_missing_or_malformed_field_is_refused_whether_the_code_exists_or_not(
    client, signing_key
):
    owner = account()
    code = issued_code(owner)

    wrong = []
    for name, changes in [
        ("sem code", {"code": None}),
        ("sem verifier", {"code_verifier": None}),
        ("verifier curto", {"code_verifier": "x" * 42}),
        ("verifier longo", {"code_verifier": "x" * 129}),
        ("verifier com quebra de linha", {"code_verifier": VERIFIER + "\n"}),
        ("verifier fora do alfabeto", {"code_verifier": "+" * 43}),
        ("sem redirect_uri", {"redirect_uri": None}),
    ]:
        existing = exchange(client, **changes)
        unknown = exchange(client, **({"code": OTHER_CODE} | changes))
        for response in (existing, unknown):
            if not refused_with(response, 400, "invalid_request"):
                wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert not used(code)
    assert not live(owner)


@pytest.mark.django_db
def test_a_malformed_device_id_does_not_consume_the_code(client, signing_key):
    owner = account()
    code = issued_code(owner)

    wrong = []
    for name, value in [
        ("sem", None),
        ("curto", "a" * 31),
        ("longo", "a" * 33),
        ("maiúsculo", "A" * 32),
        ("fora do hex", "g" * 32),
        ("com quebra de linha", DEVICE + "\n"),
    ]:
        for sent in (CODE, OTHER_CODE):
            response = exchange(client, code=sent, device_id=value)
            if not refused_with(response, 400, "invalid_request"):
                wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert not used(code)
    assert not live(owner)


@pytest.mark.django_db
def test_a_code_that_is_unknown_or_old_gets_invalid_grant(client, signing_key):
    owner = account()
    issued_code(owner, created_at=timezone.now() - 61 * SECOND)
    granted_code = "E" * 43
    issued_code(owner, code=granted_code, created_at=timezone.now() - 30 * SECOND)

    wrong = []
    for name, value in [
        ("desconhecido", OTHER_CODE),
        ("vazio", ""),
        ("curto", "curto"),
        ("não ASCII", "ç" * 43),
        ("vencido", CODE),
    ]:
        response = exchange(client, code=value)
        if not refused_with(response, 400, "invalid_grant"):
            wrong.append((name, answer(response)))

    assert not wrong, wrong
    assert not live(owner)
    granted(exchange(client, code=granted_code))


@pytest.mark.django_db
def test_a_code_lasts_less_than_sixty_seconds():
    owner = account()
    issued_code(owner, created_at=NOW - 60 * SECOND)
    issued_code(owner, code=OTHER_CODE, created_at=NOW - 59 * SECOND)

    assert redeem(hash_token(CODE), DEVICE, clock=lambda: NOW) is Denied.INVALID
    assert isinstance(redeem(hash_token(OTHER_CODE), DEVICE, clock=lambda: NOW), Issued)


@pytest.mark.django_db
def test_a_plain_challenge_is_refused(client, signing_key):
    owner = account()
    code = issued_code(owner, challenge=VERIFIER)

    response = exchange(client)

    assert refused_with(response, 400, "invalid_grant"), answer(response)
    assert not used(code)


@pytest.mark.django_db
@pytest.mark.parametrize("age", [0, 120], ids=["na hora", "depois do prazo"])
def test_a_code_used_twice_revokes_the_first_credential(client, signing_key, age):
    owner = account()
    code = issued_code(owner)
    other = device(owner, 1)
    credential = granted(exchange(client))["refresh_token"]
    AuthorizationCode.objects.filter(pk=code.pk).update(created_at=timezone.now() - age * SECOND)

    again = exchange(client)

    assert refused_with(again, 400, "invalid_grant"), answer(again)
    assert list(live(owner)) == [other]
    renewed = post(client, form(refresh_token=credential))
    assert refused_with(renewed, 400, "invalid_grant"), answer(renewed)


@pytest.mark.django_db
def test_a_second_try_without_the_proof_revokes_nothing(client, signing_key):
    owner = account()
    issued_code(owner)
    credential = granted(exchange(client))["refresh_token"]

    wrong = []
    for name, changes in [
        ("outro verifier", {"code_verifier": "x" * 43}),
        ("outra porta", {"redirect_uri": "http://127.0.0.1:49153/callback"}),
    ]:
        again = exchange(client, **changes)
        if not refused_with(again, 400, "invalid_grant"):
            wrong.append((name, answer(again)))

    assert not wrong, wrong
    assert post(client, form(refresh_token=credential)).status_code == 200


@pytest.mark.django_db
def test_the_state_of_the_account_decides(client, signing_key):
    wrong = []
    for number, (name, owner, error) in enumerate(
        [
            ("sem assinatura", account(subscribed=False), "no_entitlement"),
            ("encerrada", account(ends_in=-40 * DAY), "account_closed"),
        ]
    ):
        code = f"{number:043d}"
        row = issued_code(owner, code=code)
        response = exchange(client, code=code)
        if not refused_with(response, 400, error):
            wrong.append((name, answer(response)))
        if not used(row) or live(owner):
            wrong.append((name, "code não consumido ou credencial criada"))
    assert not wrong, wrong

    retained = account(ends_in=-DAY)
    issued_code(retained)
    # O `scope` do pedido não eleva o que a política da conta dá.
    response = exchange(client, scope="backup:rw")
    got = claims(granted(response)["access_token"], signing_key)
    assert (got["scope"], got["cota"]) == ("backup:ro", 0)


@pytest.mark.django_db
def test_the_account_state_is_not_told_without_the_proof(client, signing_key):
    owner = account(subscribed=False)
    issued_code(owner)

    response = exchange(client, code_verifier="x" * 43)

    assert refused_with(response, 400, "invalid_grant"), answer(response)


@pytest.mark.django_db
def test_a_sixth_device_is_refused(client, signing_key):
    owner = account()
    others = [device(owner, number) for number in range(5)]
    code = issued_code(owner)

    response = exchange(client)

    assert refused_with(response, 400, "device_limit"), answer(response)
    assert used(code)
    assert list(live(owner).order_by("pk")) == others


@pytest.mark.django_db
def test_a_device_that_is_already_there_replaces_its_credential(client, signing_key):
    owner = account()
    old = device(owner, 0, device_id=DEVICE)
    for number in range(1, 5):
        device(owner, number)
    issued_code(owner)

    credential = granted(exchange(client))["refresh_token"]

    old.refresh_from_db()
    assert old.revoked_at is not None
    assert live(owner).count() == 5
    assert live(owner).get(device_id=DEVICE).token_hash == hash_token(credential)


@pytest.mark.django_db
def test_an_idle_credential_of_the_same_device_is_revoked_too(client, signing_key):
    owner = account()
    old = device(owner, 0, device_id=DEVICE, used_at=timezone.now() - 100 * DAY)
    issued_code(owner)

    granted(exchange(client))

    old.refresh_from_db()
    assert old.revoked_at is not None


@pytest.mark.django_db
def test_only_credentials_used_in_the_last_ninety_days_count():
    owner = account()
    for number in range(4):
        device(owner, number, used_at=NOW - DAY)
    device(owner, 4, used_at=NOW - 90 * DAY)
    device(owner, 5, used_at=NOW - DAY, revoked_at=NOW - DAY)
    issued_code(owner, created_at=NOW)
    issued_code(owner, code=OTHER_CODE, created_at=NOW)

    assert isinstance(redeem(hash_token(CODE), DEVICE, clock=lambda: NOW), Issued)
    # Agora são cinco ativas de outros aparelhos.
    assert redeem(hash_token(OTHER_CODE), "b" * 32, clock=lambda: NOW) is Denied.DEVICE_LIMIT


@pytest.mark.django_db
def test_the_same_device_id_in_another_account_is_left_alone(client, signing_key):
    other = account()
    theirs = device(other, 0, device_id=DEVICE)
    for number in range(1, 5):
        device(other, number)
    owner = account()
    for number in range(5, 9):
        device(owner, number)
    issued_code(owner)

    granted(exchange(client))

    theirs.refresh_from_db()
    assert theirs.revoked_at is None
    assert live(owner).count() == 5


def _wait_for_blocked(count, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            # `pg_locks` é lido na hora, mesmo dentro de uma transação.
            cursor.execute("SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted")
            if cursor.fetchone()[0] >= count:
                return True
        time.sleep(0.02)
    return False


def race(owner, *calls, released=None):
    """Segura a linha da conta até todas as trocas estarem esperando, e solta."""
    outcomes, failures = [], []

    def run(call):
        try:
            outcomes.append(call())
        except Exception as error:  # noqa: BLE001 - a falha vai para a asserção
            failures.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    with transaction.atomic():
        Account.objects.select_for_update().get(pk=owner.pk)
        for thread in threads:
            thread.start()
        blocked = _wait_for_blocked(len(threads), 3)
        if released:
            released.set()
    for thread in threads:
        thread.join(15)

    assert blocked, f"as trocas não esperaram a conta; {outcomes} {failures}"
    assert not failures
    return outcomes


@pytest.mark.django_db(transaction=True)
def test_two_exchanges_of_the_same_code_leave_no_live_credential():
    owner = account()
    issued_code(owner)

    def call():
        return redeem(hash_token(CODE), DEVICE)

    outcomes = race(owner, call, call)

    assert sorted(type(outcome).__name__ for outcome in outcomes) == ["Denied", "Issued"]
    assert Denied.INVALID in outcomes
    assert DeviceCredential.objects.count() == 1
    assert not live(owner)


@pytest.mark.django_db(transaction=True)
def test_two_devices_racing_for_the_last_slot_get_only_one():
    owner = account()
    for number in range(4):
        device(owner, number)
    issued_code(owner)
    issued_code(owner, code=OTHER_CODE)

    outcomes = race(
        owner,
        lambda: redeem(hash_token(CODE), DEVICE),
        lambda: redeem(hash_token(OTHER_CODE), "b" * 32),
    )

    assert sorted(type(outcome).__name__ for outcome in outcomes) == ["Denied", "Issued"]
    assert Denied.DEVICE_LIMIT in outcomes
    assert live(owner).count() == 5


@pytest.mark.django_db(transaction=True)
def test_the_time_is_read_only_after_the_account_is_free():
    """Um code que vence enquanto a troca espera a conta não pode passar."""
    owner = account()
    issued_code(owner)
    released = threading.Event()
    seen = []

    def clock():
        seen.append(released.is_set())
        return timezone.now()

    race(owner, lambda: redeem(hash_token(CODE), DEVICE, clock=clock), released=released)

    assert seen == [True]


@pytest.mark.django_db(transaction=True)
def test_an_exchange_that_times_out_answers_503(client, signing_key, monkeypatch, caplog):
    owner = account()
    code = issued_code(owner)
    old = device(owner, 0, device_id=DEVICE)
    database = connection.settings_dict

    with psycopg.connect(
        dbname=database["NAME"],
        user=database["USER"],
        password=database["PASSWORD"],
        host=database["HOST"],
        port=database["PORT"],
    ) as holder:
        # A credencial antiga do aparelho: a troca para nela depois de já ter consumido o code.
        holder.execute("SELECT 1 FROM oauth_devicecredential FOR UPDATE")
        with monkeypatch.context() as patch:
            connection.close()
            patch.setitem(database["OPTIONS"], "options", "-c transaction_timeout=500")
            response = exchange(client)
            connection.close()
        holder.rollback()

    assert unavailable(response), answer(response)
    assert "database failure on token" in caplog.text and "25P04" in caplog.text
    assert not used(code)
    assert list(live(owner)) == [old]


@pytest.mark.django_db
def test_the_exchange_writes_no_secret_to_the_logs(client, signing_key, caplog):
    owner = account()
    issued_code(owner)
    caplog.set_level(logging.DEBUG)
    logging.getLogger("controle").debug("captura ligada")

    body = granted(exchange(client))
    exchange(client)

    logged = caplog.text + "\n".join(record.getMessage() for record in caplog.records)
    assert "captura ligada" in logged
    signature = body["access_token"].rsplit(".", 1)[1]
    secrets = (CODE, VERIFIER, body["refresh_token"], signature)
    assert [value for value in secrets if value in logged] == []


@pytest.mark.django_db
def test_an_error_report_of_the_exchange_carries_no_secret(client, signing_key, monkeypatch):
    owner = account()
    code = issued_code(owner)
    reports, hashed = [], []

    def capture(sender, request, **_):
        reporter = ExceptionReporter(request, *sys.exc_info())
        # Só o relatório em HTML imprime as variáveis locais.
        reports.append(reporter.get_traceback_text() + reporter.get_traceback_html())

    def boom(value):
        hashed.append(value)
        raise RuntimeError("falha inesperada")

    # Dentro de `redeem`, com a credencial em variável local e o code e o verifier no pedido.
    monkeypatch.setattr("apps.oauth.exchange.hash_token", boom)
    # Montada em execução: o literal não aparece no código-fonte que o relatório mostra.
    credential = "S" * 43
    monkeypatch.setattr("secrets.token_urlsafe", lambda _=None: credential)
    client.raise_request_exception = False
    got_request_exception.connect(capture)
    try:
        response = exchange(client)
    finally:
        got_request_exception.disconnect(capture)

    assert response.status_code == 500, answer(response)
    [report] = reports
    assert "falha inesperada" in report and "redirect_uri" in report
    # A credencial existia na pilha quando falhou, e a falha desfez a troca inteira.
    assert hashed == [credential]
    assert not used(code)
    assert not live(owner)
    assert [value for value in (CODE, VERIFIER, credential) if value in report] == []
