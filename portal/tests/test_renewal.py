import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection, transaction

from apps.accounts.models import Account
from apps.entitlements.issuer import Scope
from apps.entitlements.models import BackupSubscription
from apps.entitlements.policy import Entitlement
from apps.oauth.models import DeviceCredential
from apps.oauth.renewal import Refusal, Renewed, hash_token, renew

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
DAY = timedelta(days=1)
QUOTA = 10_000_000_000

# 43 caracteres base64url, e o SHA-256 dele calculado com o `sha256sum`.
TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde"
TOKEN_SHA256 = "66d27e314791655cbe60778c7fed321adb0361c32020049d17bcfd25e5934922"
OTHER_TOKEN = "B" * 43


def subscriber(ends_at=None, started_at=NOW - 60 * DAY):
    account = Account.objects.create()
    BackupSubscription.objects.create(
        account=account, started_at=started_at, ends_at=ends_at, quota_bytes=QUOTA
    )
    return account


def credential(account, token=TOKEN, used=NOW - DAY, device="a" * 32, token_hash=None):
    return DeviceCredential.objects.create(
        account=account,
        device_id=device,
        token_hash=token_hash or hash_token(token),
        last_used_at=used,
    )


def rw(account):
    return Renewed(account.id, Entitlement(Scope.BACKUP_RW, QUOTA))


def last_used(row):
    row.refresh_from_db()
    return row.last_used_at


@pytest.mark.django_db
def test_an_active_credential_gets_the_account_the_scope_and_the_quota():
    account = subscriber()
    row = credential(account)
    other = subscriber()
    other_row = credential(other, token=OTHER_TOKEN)

    assert renew(TOKEN, NOW) == rw(account)
    assert last_used(row) == NOW
    assert last_used(other_row) == NOW - DAY


@pytest.mark.django_db
def test_the_stored_value_is_the_sha256_of_the_credential():
    account = subscriber()
    credential(account, token_hash=TOKEN_SHA256)

    assert renew(TOKEN, NOW) == rw(account)


def test_the_table_has_no_column_for_the_credential_itself():
    columns = {field.name for field in DeviceCredential._meta.get_fields()}

    assert columns == {
        "id",
        "token_hash",
        "account",
        "device_id",
        "created_at",
        "last_used_at",
        "revoked_at",
        # O nome que a pessoa deu ao aparelho, em claro (ADR 0011, item 12b).
        "label",
        # Quando a senha foi digitada no login que conectou o aparelho (ADR 0011, item 8).
        "authenticated_at",
    }


@pytest.mark.django_db
def test_an_unknown_or_malformed_credential_is_refused():
    account = subscriber()
    credential(account)
    assert renew(TOKEN, NOW) == rw(account)

    # As linhas abaixo existem com o hash do valor mal formado: só a checagem de formato recusa.
    malformed = ["x" * 42, "x" * 44, "x" * 42 + "+", "x" * 42 + "=", "x" * 43 + "\n"]
    for index, token in enumerate(malformed):
        credential(account, token=token, device=f"{index:032x}")

    wrong = [
        repr(t) for t in [OTHER_TOKEN, "", "é" * 43, *malformed] if renew(t, NOW) != Refusal.INVALID
    ]

    assert not wrong, wrong


@pytest.mark.django_db
def test_a_revoked_credential_is_refused_and_its_last_use_is_kept():
    # Conta encerrada também: a credencial revogada não pode descobrir o estado da conta.
    account = subscriber(ends_at=NOW - 40 * DAY)
    row = credential(account)
    assert renew(TOKEN, NOW - SECOND) == Refusal.CLOSED
    DeviceCredential.objects.filter(pk=row.pk).update(revoked_at=NOW, last_used_at=NOW - DAY)

    assert renew(TOKEN, NOW) == Refusal.INVALID
    assert last_used(row) == NOW - DAY


@pytest.mark.django_db
def test_ninety_days_without_use_expire_the_credential():
    account = subscriber()
    alive = credential(account, used=NOW - 90 * DAY + SECOND)
    dead = credential(account, token=OTHER_TOKEN, used=NOW - 90 * DAY, device="b" * 32)

    assert renew(TOKEN, NOW) == rw(account)
    assert renew(OTHER_TOKEN, NOW) == Refusal.INVALID
    assert last_used(alive) == NOW
    assert last_used(dead) == NOW - 90 * DAY


@pytest.mark.django_db
def test_the_state_of_the_account_decides_the_answer():
    account = subscriber(ends_at=NOW + DAY)
    credential(account)
    subscription = account.backup_subscription
    assert renew(TOKEN, NOW) == rw(account)

    subscription.ends_at = NOW - DAY
    subscription.save()
    read_only = Renewed(account.id, Entitlement(Scope.BACKUP_RO, 0))
    assert renew(TOKEN, NOW) == read_only

    subscription.ends_at = NOW - 30 * DAY
    subscription.save()
    DeviceCredential.objects.update(last_used_at=NOW - DAY)
    assert renew(TOKEN, NOW) == Refusal.CLOSED
    # O `UPDATE` vem antes do estado da conta (ADR 0011, item 6): a tentativa conta como uso.
    assert DeviceCredential.objects.get().last_used_at == NOW

    subscription.ends_at = None
    subscription.save()
    assert renew(TOKEN, NOW) == rw(account)

    subscription.started_at = NOW + DAY
    subscription.save()
    assert renew(TOKEN, NOW) == Refusal.INVALID

    subscription.delete()
    assert renew(TOKEN, NOW) == Refusal.INVALID


def _wait_for_a_blocked_lock(deadline_seconds):
    deadline = time.monotonic() + deadline_seconds
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            # Só conta quem espera por ESTA conexão, não qualquer trava do servidor.
            cursor.execute(
                "SELECT count(*) FROM pg_locks "
                "WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
            )
            if cursor.fetchone()[0]:
                return True
        time.sleep(0.02)
    return False


@pytest.mark.django_db(transaction=True)
def test_a_renewal_waits_for_a_revocation_in_flight_and_is_refused():
    account = subscriber()
    row = credential(account)
    outcome = []

    def run():
        try:
            outcome.append(renew(TOKEN, NOW))
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        DeviceCredential.objects.filter(pk=row.pk).update(revoked_at=NOW)
        thread.start()
        blocked = _wait_for_a_blocked_lock(3)
    thread.join(10)

    assert blocked, f"a renovação não esperou a revogação; respondeu {outcome}"
    assert outcome == [Refusal.INVALID]
    row.refresh_from_db()
    assert (row.revoked_at, row.last_used_at) == (NOW, NOW - DAY)
