from datetime import UTC, datetime, timedelta

import pytest
from django.db import IntegrityError, transaction

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.oauth.models import DeviceCredential

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


def credential(account, **changes):
    fields = {"token_hash": "1" * 64, "device_id": "a" * 32, **changes}
    return DeviceCredential.objects.create(account=account, **fields)


def accepted(create):
    try:
        with transaction.atomic():
            create()
    except IntegrityError:
        return False
    return True


@pytest.mark.django_db
def test_the_database_refuses_a_second_active_credential_for_the_same_device():
    account = Account.objects.create()
    first = credential(account)

    assert not accepted(lambda: credential(account, token_hash="2" * 64))
    assert accepted(lambda: credential(Account.objects.create(), token_hash="3" * 64))

    DeviceCredential.objects.filter(pk=first.pk).update(revoked_at=NOW)
    assert accepted(lambda: credential(account, token_hash="4" * 64))


@pytest.mark.django_db
def test_the_database_refuses_malformed_credentials():
    account = Account.objects.create()
    assert accepted(lambda: credential(account, device_id="0" * 32))
    cases = [
        ("hash repetido", {}),
        ("hash curto", {"token_hash": "2" * 63}),
        ("hash em maiúsculas", {"token_hash": "A" * 64}),
        ("device_id curto", {"token_hash": "3" * 64, "device_id": "b" * 31}),
        ("device_id fora do hex", {"token_hash": "4" * 64, "device_id": "g" * 32}),
    ]

    wrong = []
    for name, changes in cases:
        if accepted(lambda fields=changes: credential(account, **fields)):
            wrong.append(name)

    assert not wrong, wrong


@pytest.mark.django_db
def test_the_database_refuses_an_impossible_subscription():
    def subscribe(ends_at=None, quota_bytes=0):
        BackupSubscription.objects.create(
            account=Account.objects.create(),
            started_at=NOW,
            ends_at=ends_at,
            quota_bytes=quota_bytes,
        )

    assert accepted(lambda: subscribe(ends_at=NOW))
    assert accepted(lambda: subscribe())
    assert not accepted(lambda: subscribe(ends_at=NOW - timedelta(seconds=1)))
    assert not accepted(lambda: subscribe(quota_bytes=-1))
