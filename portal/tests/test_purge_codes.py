"""O expurgo dos codes de login com mais de 24 horas (ADR 0011, item 4)."""

from datetime import timedelta
from io import StringIO

import psycopg
import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone
from test_code_exchange import (
    DEVICE,
    NOW,
    SECOND,
    account,
    exchange,
    issued_code,
    live,
)
from test_token_endpoint import answer, refused_with

from apps.oauth.exchange import Denied, purge_codes, redeem
from apps.oauth.management.commands import purge_authorization_codes as command
from apps.oauth.models import AuthorizationCode

pytestmark = pytest.mark.django_db

HOUR = timedelta(hours=1)
DAY_OLD = 24 * HOUR


def code_aged(owner, number, age, used=False, now=None):
    now = now or timezone.now()
    row = issued_code(owner, code=f"{number:043d}", created_at=now - age)
    if used:
        AuthorizationCode.objects.filter(pk=row.pk).update(used_at=now - age + SECOND)
    return row


def remaining():
    return set(AuthorizationCode.objects.values_list("pk", flat=True))


def purge():
    out = StringIO()
    call_command("purge_authorization_codes", stdout=out)
    return out.getvalue().strip()


def test_the_command_deletes_used_and_unused_codes_older_than_a_day():
    owner = account()
    code_aged(owner, 1, 25 * HOUR)
    code_aged(owner, 2, 25 * HOUR, used=True)

    said = purge()

    assert remaining() == set()
    assert said == "2 códigos de login apagados"


def test_the_command_keeps_the_codes_of_the_last_day():
    owner = account()
    kept = {
        code_aged(owner, 1, 23 * HOUR).pk,
        code_aged(owner, 2, HOUR, used=True).pk,
        code_aged(owner, 3, timedelta(0)).pk,
    }
    old = code_aged(owner, 4, 25 * HOUR)
    assert remaining() == kept | {old.pk}

    purge()

    assert remaining() == kept


def test_a_code_of_exactly_a_day_stays_and_a_second_older_goes():
    owner = account()
    edge = code_aged(owner, 1, DAY_OLD, now=NOW)
    code_aged(owner, 2, DAY_OLD + SECOND, now=NOW)

    deleted = purge_codes(NOW, 10)

    assert deleted == 1
    assert remaining() == {edge.pk}


def test_each_call_deletes_at_most_one_batch():
    owner = account()
    for number in range(5):
        code_aged(owner, number, 25 * HOUR, now=NOW)

    assert purge_codes(NOW, 2) == 2
    assert AuthorizationCode.objects.count() == 3


def test_the_command_deletes_in_batches_until_nothing_is_left(monkeypatch):
    owner = account()
    for number in range(5):
        code_aged(owner, number, 25 * HOUR)
    batches = []

    def counted(now, batch):
        batches.append((batch, purge_codes(now, batch)))
        return batches[-1][1]

    monkeypatch.setattr(command, "BATCH", 2)
    monkeypatch.setattr(command, "purge_codes", counted)

    said = purge()

    assert batches == [(2, 2), (2, 2), (2, 1), (2, 0)]
    assert said == "5 códigos de login apagados"


@pytest.mark.django_db(transaction=True)
def test_a_code_locked_by_someone_else_is_left_for_the_next_run():
    owner = account()
    locked = code_aged(owner, 1, 25 * HOUR)
    code_aged(owner, 2, 25 * HOUR)
    database = connection.settings_dict

    with psycopg.connect(
        dbname=database["NAME"],
        user=database["USER"],
        password=database["PASSWORD"],
        host=database["HOST"],
        port=database["PORT"],
    ) as holder:
        # Uma trava de linha, como a que "desconectar todos" segura até o `commit`.
        lock = "SELECT 1 FROM oauth_authorizationcode WHERE id = %s FOR UPDATE"
        holder.execute(lock, [locked.pk])

        deleted = purge_codes(timezone.now(), 10)

    assert deleted == 1
    assert remaining() == {locked.pk}
    assert purge_codes(timezone.now(), 10) == 1


def test_the_command_with_nothing_to_delete_says_zero():
    assert purge() == "0 códigos de login apagados"


def used_code(client, age):
    """Um code trocado de verdade, e envelhecido depois."""
    owner = account()
    code = issued_code(owner)
    assert exchange(client).status_code == 200
    AuthorizationCode.objects.filter(pk=code.pk).update(created_at=timezone.now() - age)
    assert live(owner).count() == 1
    return owner, code


def test_the_credential_of_a_deleted_code_keeps_working(client, signing_key):
    owner, code = used_code(client, 25 * HOUR)

    purge()

    assert remaining() == set()
    assert live(owner).count() == 1


def test_a_used_code_of_the_last_day_still_revokes_after_the_purge(client, signing_key):
    owner, code = used_code(client, 23 * HOUR)

    purge()
    response = exchange(client)

    assert refused_with(response, 400, "invalid_grant"), answer(response)
    assert live(owner).count() == 0


def test_a_deleted_used_code_is_refused_without_revoking(client, signing_key):
    owner, code = used_code(client, 25 * HOUR)

    purge()
    assert remaining() == set()
    response = exchange(client)

    assert refused_with(response, 400, "invalid_grant"), answer(response)
    assert live(owner).count() == 1


def test_a_code_deleted_during_the_exchange_is_refused(client, signing_key):
    owner, code = used_code(client, 25 * HOUR)

    def clock():
        # O relógio é lido depois da trava da conta, que o expurgo não pega.
        AuthorizationCode.objects.filter(pk=code.pk).delete()
        return timezone.now()

    assert redeem(code.code_hash, DEVICE, clock) is Denied.INVALID
    assert live(owner).count() == 1
