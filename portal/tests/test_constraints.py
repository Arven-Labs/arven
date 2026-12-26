from datetime import UTC, datetime, timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.oauth.models import AuthorizationCode, DeviceCredential

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


def credential(account, **changes):
    fields = {"token_hash": "1" * 64, "device_id": "a" * 32, **changes}
    return DeviceCredential.objects.create(account=account, **fields)


def refused_by(create):
    """O nome da restrição que recusou, ou None se o banco aceitou."""
    try:
        with transaction.atomic():
            create()
    except IntegrityError as error:
        # `NOT NULL` não traz nome de restrição, e não pode passar por aceito.
        return error.__cause__.diag.constraint_name or str(error)
    return None


@pytest.mark.django_db
def test_the_database_refuses_a_second_active_credential_for_the_same_device():
    account = Account.objects.create()
    first = credential(account)

    second = refused_by(lambda: credential(account, token_hash="2" * 64))
    assert second == "one_active_credential_per_device"
    assert refused_by(lambda: credential(Account.objects.create(), token_hash="3" * 64)) is None

    DeviceCredential.objects.filter(pk=first.pk).update(revoked_at=NOW)
    assert refused_by(lambda: credential(account, token_hash="4" * 64)) is None


@pytest.mark.django_db
def test_the_database_refuses_malformed_credentials():
    account = Account.objects.create()
    assert refused_by(lambda: credential(account, device_id="0" * 32)) is None
    by_hash = "credential_hash_is_sha256_hex"
    by_device = "credential_device_id_is_32_hex"
    cases = [
        ("hash repetido", "credential_hash_unique", {}),
        ("hash curto", by_hash, {"token_hash": "2" * 63}),
        ("hash em maiúsculas", by_hash, {"token_hash": "A" * 64}),
        ("device_id curto", by_device, {"token_hash": "3" * 64, "device_id": "b" * 31}),
        ("device_id fora do hex", by_device, {"token_hash": "4" * 64, "device_id": "g" * 32}),
        ("device_id em maiúsculas", by_device, {"token_hash": "5" * 64, "device_id": "A" * 32}),
    ]

    wrong = []
    for name, constraint, changes in cases:
        got = refused_by(lambda fields=changes: credential(account, **fields))
        if got != constraint:
            wrong.append(f"{name}: {got}")

    assert not wrong, wrong


def authorization_code(account, **changes):
    fields = {
        "code_hash": "1" * 64,
        "code_challenge": "c" * 43,
        "redirect_uri": "http://127.0.0.1:49152/callback",
        **changes,
    }
    return AuthorizationCode.objects.create(account=account, **fields)


@pytest.mark.django_db
def test_the_database_refuses_malformed_authorization_codes():
    account = Account.objects.create()
    assert refused_by(lambda: authorization_code(account)) is None
    by_hash = "code_hash_is_sha256_hex"
    by_challenge = "code_challenge_is_s256"
    by_uri = "code_redirect_uri_is_loopback"
    cases = [
        ("hash repetido", "code_hash_unique", {}),
        ("hash curto", by_hash, {"code_hash": "2" * 63}),
        ("hash em maiúsculas", by_hash, {"code_hash": "A" * 64}),
        ("challenge curto", by_challenge, {"code_challenge": "c" * 42}),
        ("challenge fora do alfabeto", by_challenge, {"code_challenge": "+" * 43}),
        ("uri vazia", by_uri, {"redirect_uri": ""}),
        ("localhost", by_uri, {"redirect_uri": "http://localhost:1/callback"}),
        ("outro host", by_uri, {"redirect_uri": "http://127.0.0.1.example:1/callback"}),
        ("host com ponto trocado", by_uri, {"redirect_uri": "http://127a0.0.1:1/callback"}),
        ("https", by_uri, {"redirect_uri": "https://127.0.0.1:1/callback"}),
        ("sem porta", by_uri, {"redirect_uri": "http://127.0.0.1/callback"}),
        ("porta vazia", by_uri, {"redirect_uri": "http://127.0.0.1:/callback"}),
        ("porta de 6 dígitos", by_uri, {"redirect_uri": "http://127.0.0.1:123456/callback"}),
        ("userinfo", by_uri, {"redirect_uri": "http://127.0.0.1:1@evil.example/callback"}),
        ("outro caminho", by_uri, {"redirect_uri": "http://127.0.0.1:1/outro"}),
        ("com query", by_uri, {"redirect_uri": "http://127.0.0.1:1/callback?a=b"}),
        ("prefixo antes", by_uri, {"redirect_uri": "xhttp://127.0.0.1:1/callback"}),
    ]

    wrong = []
    for number, (name, constraint, changes) in enumerate(cases):
        fields = {"code_hash": f"{number + 3:064x}"} | changes
        if name == "hash repetido":
            fields = {}
        got = refused_by(lambda fields=fields: authorization_code(account, **fields))
        if got != constraint:
            wrong.append(f"{name}: {got}")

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

    assert refused_by(lambda: subscribe(ends_at=NOW)) is None
    assert refused_by(lambda: subscribe()) is None
    before_start = refused_by(lambda: subscribe(ends_at=NOW - timedelta(seconds=1)))
    assert before_start == "subscription_ends_after_it_starts"
    assert refused_by(lambda: subscribe(quota_bytes=-1)) is not None


@pytest.mark.django_db
def test_an_account_with_a_credential_or_a_subscription_is_not_deleted():
    with_credential = Account.objects.create()
    credential(with_credential)
    with_subscription = Account.objects.create()
    BackupSubscription.objects.create(account=with_subscription, started_at=NOW, quota_bytes=0)

    for account in (with_credential, with_subscription):
        with pytest.raises(ProtectedError):
            account.delete()


@pytest.mark.django_db
def test_the_connection_carries_the_timeouts_and_the_isolation_level():
    expected = {
        "statement_timeout": "10s",
        "lock_timeout": "5s",
        "transaction_timeout": "12s",
        "transaction_isolation": "read committed",
    }
    got = {}
    with connection.cursor() as cursor:
        for name in expected:
            cursor.execute("SELECT current_setting(%s)", [name])
            got[name] = cursor.fetchone()[0]

    assert got == expected
