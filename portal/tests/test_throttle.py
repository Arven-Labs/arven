"""Limite de taxa do `POST /oauth/token` (ADR 0011, item 10)."""

import re
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from django.core.management import call_command
from django.db import OperationalError, connection, transaction
from django.test import RequestFactory
from test_code_exchange import _wait_for_blocked, account, exchange_form, issued_code
from test_renewal import OTHER_TOKEN, TOKEN
from test_token_endpoint import answer, form, post, refused_with, subscriber, unavailable, unused

from apps.oauth import server, throttle
from apps.oauth.models import RateWindow

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)  # começo de uma janela
WINDOW = timedelta(seconds=600)
# O `REMOTE_ADDR` do cliente de teste do Django.
IP = "127.0.0.1"
OTHER_IP = "203.0.113.9"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """O relógio do limitador parado: `clock[0]` é o agora."""
    moment = [NOW]
    monkeypatch.setattr(throttle, "clock", lambda: moment[0])
    return moment


def limited(response, seconds):
    return refused_with(response, 429, "rate_limited") and response.headers.get(
        "Retry-After"
    ) == str(seconds)


def exhaust_ip(ip=IP):
    for _ in range(300):
        throttle.retry_after(ip, "")
    assert throttle.retry_after(ip, "") is not None, "o balde do IP não encheu"


def exhaust_credential(token=TOKEN, ip=OTHER_IP):
    for _ in range(30):
        throttle.retry_after(ip, token)
    assert throttle.retry_after(ip, token) is not None, "o balde da credencial não encheu"


@pytest.mark.django_db
def test_a_credential_gets_thirty_renewals_per_window(client, signing_key, clock, caplog):
    subscriber()
    clock[0] = NOW + timedelta(seconds=7)

    statuses = [post(client).status_code for _ in range(30)]
    response = post(client)

    assert statuses == [200] * 30
    assert limited(response, 593), (answer(response), response.headers.get("Retry-After"))
    assert "rate limit reached: credential bucket" in caplog.text
    assert TOKEN not in caplog.text


@pytest.mark.django_db
def test_the_next_window_accepts_again_and_the_wait_is_never_zero(client, signing_key, clock):
    subscriber()
    exhaust_credential()
    clock[0] = NOW + WINDOW - timedelta(milliseconds=500)
    last_instant = post(client)

    clock[0] = NOW + WINDOW

    assert limited(last_instant, 1), answer(last_instant)
    assert post(client).status_code == 200


@pytest.mark.django_db
def test_an_address_gets_three_hundred_requests_and_then_no_new_credential_row(
    client, signing_key, caplog
):
    statuses = [post(client, form(refresh_token=f"{n:043d}")).status_code for n in range(300)]
    before = RateWindow.objects.count()
    response = post(client, form(refresh_token="Z" * 43))

    assert statuses == [400] * 300
    assert limited(response, 600), answer(response)
    assert before == 301
    assert RateWindow.objects.count() == before
    assert "rate limit reached: ip bucket" in caplog.text
    assert IP not in caplog.text


@pytest.mark.django_db
def test_one_full_bucket_does_not_touch_the_others(client, signing_key):
    subscriber()
    subscriber(token=OTHER_TOKEN, device="b" * 32)
    exhaust_credential()

    mine = post(client)
    theirs = post(client, form(refresh_token=OTHER_TOKEN))
    exhaust_ip()
    same_ip = post(client, form(refresh_token=OTHER_TOKEN))
    other_ip = post(client, form(refresh_token=OTHER_TOKEN), REMOTE_ADDR=OTHER_IP)

    assert limited(mine, 600), answer(mine)
    assert theirs.status_code == 200
    assert limited(same_ip, 600), answer(same_ip)
    assert other_ip.status_code == 200


@pytest.mark.django_db
def test_a_limited_code_exchange_does_not_spend_the_code(client, signing_key):
    code = issued_code(account())
    exhaust_ip()

    refused = post(client, exchange_form())
    code.refresh_from_db()
    spent = code.used_at
    accepted = post(client, exchange_form(), REMOTE_ADDR=OTHER_IP)

    assert limited(refused, 600), answer(refused)
    assert spent is None
    assert accepted.status_code == 200, answer(accepted)


@pytest.mark.django_db
def test_revoke_is_never_limited(client, signing_key):
    row = subscriber()
    exhaust_ip()
    before = RateWindow.objects.count()

    response = client.post(
        "/oauth/revoke",
        data=f"token={TOKEN}&client_id=anchor-desktop",
        content_type="application/x-www-form-urlencoded",
        secure=True,
    )

    row.refresh_from_db()
    assert response.status_code == 200
    assert row.revoked_at is not None
    assert RateWindow.objects.count() == before


@pytest.mark.django_db
def test_a_malformed_token_counts_only_the_address(client, signing_key):
    malformed = "curto"
    post(client, form(refresh_token=malformed))

    assert RateWindow.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("value", ["A" * 42, "A" * 44, "A" * 43 + "\n", "A" * 42 + "!"])
def test_only_something_shaped_like_a_credential_gets_a_row_of_its_own(value):
    throttle.retry_after(IP, value)

    assert RateWindow.objects.count() == 1


@pytest.mark.parametrize(
    ("proxy", "meta", "expected"),
    [
        (False, {"REMOTE_ADDR": "203.0.113.7"}, "203.0.113.7"),
        (False, {"REMOTE_ADDR": "203.0.113.7", "HTTP_X_FORWARDED_FOR": "6.6.6.6"}, "203.0.113.7"),
        (False, {"REMOTE_ADDR": ""}, None),
        (False, {"REMOTE_ADDR": "lixo"}, None),
        (True, {"HTTP_X_FORWARDED_FOR": "6.6.6.6, 203.0.113.7"}, "203.0.113.7"),
        (True, {"HTTP_X_FORWARDED_FOR": " 203.0.113.7 "}, "203.0.113.7"),
        (True, {"REMOTE_ADDR": "203.0.113.7"}, None),
        (True, {"HTTP_X_FORWARDED_FOR": "203.0.113.7, lixo"}, None),
        (True, {"HTTP_X_FORWARDED_FOR": "203.0.113.7,"}, None),
        (False, {"REMOTE_ADDR": "2001:db8:1:2::1"}, "2001:db8:1:2::/64"),
        (False, {"REMOTE_ADDR": "2001:db8:1:2:ffff:ffff:ffff:ffff"}, "2001:db8:1:2::/64"),
        (False, {"REMOTE_ADDR": "2001:db8:1:3::1"}, "2001:db8:1:3::/64"),
        (False, {"REMOTE_ADDR": "::1"}, "::/64"),
        (False, {"REMOTE_ADDR": "fe80::1%eth0"}, "fe80::/64"),
        (False, {"REMOTE_ADDR": "::ffff:203.0.113.7"}, "203.0.113.7"),
    ],
)
def test_the_address_of_the_client(settings, proxy, meta, expected):
    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if proxy else None
    request = RequestFactory().post("/oauth/token")
    del request.META["REMOTE_ADDR"]
    request.META.update(meta)

    assert throttle.client_ip(request) == expected


@pytest.mark.django_db
def test_the_address_behind_the_proxy_picks_the_bucket(client, signing_key, settings):
    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    subscriber()
    exhaust_ip("203.0.113.7")

    def send(forwarded):
        return post(client, HTTP_X_FORWARDED_PROTO="https", HTTP_X_FORWARDED_FOR=forwarded)

    full = send("6.6.6.6, 203.0.113.7")
    free = send("203.0.113.7, 203.0.113.8")

    assert limited(full, 600), answer(full)
    assert free.status_code == 200


@pytest.mark.django_db
def test_without_a_client_address_nothing_is_issued(client, signing_key, settings, caplog):
    row = subscriber()

    garbage = post(client, REMOTE_ADDR="lixo")
    settings.SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    missing = post(client, HTTP_X_FORWARDED_PROTO="https")

    assert unavailable(garbage), answer(garbage)
    assert unavailable(missing), answer(missing)
    assert "X-Forwarded-For" in caplog.text
    assert unused(row)


@pytest.mark.django_db
def test_the_table_keeps_neither_the_address_nor_the_credential(settings, clock):
    throttle.retry_after(OTHER_IP, TOKEN)
    first = set(RateWindow.objects.values_list("key", flat=True))
    # O mesmo valor nos dois escopos, noutra janela e com outro segredo dá outra chave.
    throttle.retry_after(TOKEN, TOKEN)
    clock[0] = NOW + WINDOW
    throttle.retry_after(OTHER_IP, TOKEN)
    settings.SECRET_KEY = "outro-segredo"
    throttle.retry_after(OTHER_IP, TOKEN)

    keys = list(RateWindow.objects.values_list("key", flat=True))
    assert len(first) == 2
    assert len(keys) == 7
    assert all(re.fullmatch(r"[0-9a-f]{64}", key) for key in keys), keys
    assert not any(OTHER_IP in key or TOKEN in key for key in keys)


@pytest.mark.django_db
def test_a_failing_sweep_does_not_change_the_answer(client, signing_key, monkeypatch, caplog):
    subscriber()
    calls = []

    def broken(now, batch=None):
        calls.append(batch)
        raise OperationalError("detalhe-que-nao-vai-para-o-log")

    monkeypatch.setattr(throttle, "sweep", broken)

    response = post(client)
    # Os dois baldes são novos no primeiro pedido e não no segundo: uma limpeza só.
    post(client)

    assert response.status_code == 200, answer(response)
    assert calls == [100]
    assert "OperationalError" in caplog.text
    assert "detalhe-que-nao-vai-para-o-log" not in caplog.text


@pytest.mark.django_db
def test_a_database_failure_after_the_count_still_answers_503(client, signing_key, monkeypatch):
    subscriber()

    def broken(*_args):
        raise OperationalError("fora do ar")

    monkeypatch.setattr(server, "renew", broken)

    response = post(client)

    assert unavailable(response), answer(response)
    assert RateWindow.objects.count() == 2


@pytest.mark.django_db
def test_each_count_and_the_sweep_ask_for_their_own_timeouts(monkeypatch):
    real = throttle._short_transaction
    asked = []

    def spy(*timeouts):
        asked.append(timeouts)
        return real(*timeouts)

    monkeypatch.setattr(throttle, "_short_transaction", spy)

    throttle.retry_after(IP, TOKEN)

    assert asked == [("2s", "1s"), ("2s", "1s"), ("500ms", "500ms")]


@pytest.mark.django_db
def test_one_new_bucket_is_enough_to_sweep(monkeypatch):
    calls = []
    monkeypatch.setattr(throttle, "sweep", lambda now, batch=None: calls.append(batch))

    throttle.retry_after(OTHER_IP, TOKEN)
    # Endereço novo e credencial já contada: o balde novo não é o último.
    throttle.retry_after(IP, TOKEN)

    assert calls == [100, 100]


def old_rows(amount, age):
    RateWindow.objects.bulk_create(
        RateWindow(key=f"{age.total_seconds():.0f}-{n}", window_start=NOW - age, count=1)
        for n in range(amount)
    )


@pytest.mark.django_db
def test_old_windows_are_swept_in_batches_and_purged_by_the_command():
    hour = timedelta(hours=1)
    # Duas janelas é o limite: com essa idade fica, um segundo a mais sai.
    edge, past = 2 * WINDOW, 2 * WINDOW + timedelta(seconds=1)
    old_rows(150, hour)
    old_rows(1, edge)
    old_rows(1, past)

    throttle.retry_after(IP, "")

    def left(age):
        return RateWindow.objects.filter(window_start=NOW - age).count()

    assert (left(hour), left(past), left(edge)) == (50, 1, 1)

    old_rows(1100, timedelta(hours=2))
    call_command("purge_rate_windows")

    assert (left(hour), left(past), left(timedelta(hours=2))) == (0, 0, 0)
    assert (left(edge), RateWindow.objects.count()) == (1, 2)


def concurrent_counts():
    """Trava a tabela para escrita (a leitura passa), solta duas contagens e só então libera:
    quem lê e grava em dois passos lê o mesmo número nas duas."""
    failures = []

    def run():
        try:
            throttle.retry_after(IP, "")
        except Exception as error:  # noqa: BLE001 - a falha vai para a asserção
            failures.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("LOCK TABLE oauth_ratewindow IN SHARE MODE")
        for thread in threads:
            thread.start()
        blocked = _wait_for_blocked(2, 0.8)
    for thread in threads:
        thread.join(15)
    return blocked, failures


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_first_requests_are_both_counted():
    blocked, failures = concurrent_counts()

    assert blocked, failures
    assert not failures
    assert list(RateWindow.objects.values_list("count", flat=True)) == [2]


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_requests_on_a_live_window_are_both_counted():
    throttle.retry_after(IP, "")
    assert RateWindow.objects.count() == 1

    blocked, failures = concurrent_counts()

    assert blocked, failures
    assert not failures
    assert list(RateWindow.objects.values_list("count", flat=True)) == [3]


@pytest.mark.django_db(transaction=True)
def test_a_stuck_counter_answers_503_quickly(client, signing_key, caplog):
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
        holder.execute("SELECT 1 FROM oauth_ratewindow FOR UPDATE")
        started = time.monotonic()
        response = post(client)
        waited = time.monotonic() - started
        holder.rollback()

    assert unavailable(response), answer(response)
    # O `lock_timeout` da conexão é 5 s; o do contador, 1 s. O SQLSTATE diz qual prazo cortou:
    # sem o `lock_timeout`, o `statement_timeout` daria `57014`.
    assert 0.5 < waited < 4, waited
    assert "55P03" in caplog.text


@pytest.mark.django_db(transaction=True)
def test_a_short_transaction_cuts_a_slow_statement():
    with (
        pytest.raises(OperationalError) as caught,
        throttle._short_transaction("2s", "1s") as cursor,
    ):
        cursor.execute("SELECT pg_sleep(3)")

    assert caught.value.__cause__.sqlstate == "57014"


@pytest.mark.django_db(transaction=True)
def test_a_slow_sweep_is_cut_and_does_not_reach_the_request(monkeypatch, caplog):
    def slow(now, batch=None):
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_sleep(1.5)")

    monkeypatch.setattr(throttle, "sweep", slow)

    assert throttle.retry_after(IP, "") is None
    assert "rate window sweep failed: OperationalError" in caplog.text
