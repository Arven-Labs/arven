"""`manage.py backup_subscription`: a liberação manual da assinatura do backup (ADR 0007)."""

import uuid
from datetime import UTC, datetime, timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account
from apps.entitlements.issuer import Scope
from apps.entitlements.management.commands import backup_subscription
from apps.entitlements.models import BackupSubscription
from apps.entitlements.policy import Denial, Entitlement, evaluate

# 09:00 de 10/01/2027 em São Paulo.
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
# 00:00 de 01/02/2027 em São Paulo: o fim de quem pagou até 31/01.
END_OF_JANUARY = datetime(2027, 2, 1, 3, 0, tzinfo=UTC)
GIB = 1024**3
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    def set_to(moment):
        monkeypatch.setattr(backup_subscription, "clock", lambda: moment)

    set_to(NOW)
    return set_to


def run(*args):
    out = StringIO()
    call_command("backup_subscription", *args, stdout=out)
    return out.getvalue()


def grant(account, until="2027-01-31", quota="10", *extra):
    account_id = str(getattr(account, "pk", account))
    return run("grant", account_id, "--until", until, "--quota-gib", quota, *extra)


def subscribed(ends_at=None, started_at=NOW - 60 * DAY, quota=5 * GIB):
    account = Account.objects.create()
    BackupSubscription.objects.create(
        account=account, started_at=started_at, ends_at=ends_at, quota_bytes=quota
    )
    return account


def rows():
    return list(
        BackupSubscription.objects.order_by("pk").values_list(
            "account_id", "started_at", "ends_at", "quota_bytes"
        )
    )


def refused(match, *args):
    before = rows()
    with pytest.raises(CommandError, match=match):
        run(*args)
    assert rows() == before


def test_grant_opens_read_and_write_until_the_end_of_the_last_paid_day():
    account = Account.objects.create()

    out = grant(account)

    subscription = BackupSubscription.objects.get(account=account)
    assert subscription.started_at == NOW
    assert subscription.ends_at == END_OF_JANUARY
    assert evaluate(subscription, NOW) == Entitlement(Scope.BACKUP_RW, 10 * GIB)
    assert evaluate(subscription, END_OF_JANUARY - MINUTE).scope is Scope.BACKUP_RW
    assert evaluate(subscription, END_OF_JANUARY) == Entitlement(Scope.BACKUP_RO, 0)
    assert str(account.pk) in out
    assert "10 GiB" in out
    assert "último dia pago 2027-01-31" in out
    assert "próximo token: backup:rw, 10 GiB" in out


def test_grant_renews_and_keeps_the_start():
    account = subscribed(ends_at=NOW + DAY)

    grant(account, until="2027-02-28", quota="20")

    assert rows() == [
        (account.pk, NOW - 60 * DAY, datetime(2027, 3, 1, 3, 0, tzinfo=UTC), 20 * GIB)
    ]


def test_grant_gives_a_date_to_an_open_ended_subscription():
    account = subscribed(ends_at=None)

    grant(account)

    assert BackupSubscription.objects.get(account=account).ends_at == END_OF_JANUARY


def test_today_in_sao_paulo_is_accepted_and_yesterday_is_not(clock):
    # 22:00 de 09/01 em São Paulo, já dia 10 em UTC.
    clock(datetime(2027, 1, 10, 1, 0, tzinfo=UTC))
    account = Account.objects.create()

    refused("passado", "grant", str(account.pk), "--until", "2027-01-08", "--quota-gib", "1")
    grant(account, until="2027-01-09")

    assert BackupSubscription.objects.get(account=account).ends_at == datetime(
        2027, 1, 10, 3, 0, tzinfo=UTC
    )


@pytest.mark.parametrize("quota", ["1", "1024"])
def test_the_quota_limits_are_accepted(quota):
    account = Account.objects.create()

    grant(account, quota=quota)

    assert BackupSubscription.objects.get(account=account).quota_bytes == int(quota) * GIB


@pytest.mark.parametrize("quota", ["0", "1025", "-1", "1.5", "+10", "1_0", " 10", "dez", ""])
def test_a_bad_quota_is_refused(quota):
    account = subscribed(ends_at=NOW + DAY)

    # O texto inteiro: a recusa de redução também fala em "cota".
    refused(
        "cota inválida",
        "grant",
        str(account.pk),
        "--until",
        "2027-01-31",
        f"--quota-gib={quota}",
    )


@pytest.mark.parametrize(
    "until", ["31/01/2027", "20270131", "2027-02-30", "2027-W04-7", "9999-12-31", "amanhã"]
)
def test_a_bad_date_is_refused(until):
    account = subscribed(ends_at=NOW + DAY)

    expected = "data (inválida|longe)"
    refused(expected, "grant", str(account.pk), "--until", until, "--quota-gib", "10")


@pytest.mark.parametrize("action", ["grant", "end", "show"])
def test_an_unknown_or_malformed_account_is_refused(action):
    subscribed()
    extra = ["--until", "2027-01-31", "--quota-gib", "10"] if action == "grant" else []

    refused("não existe", action, str(uuid.uuid7()), *extra)
    refused("account_id", action, "abc", *extra)
    assert Account.objects.count() == 1


def test_end_leaves_thirty_days_of_reading():
    account = subscribed(ends_at=NOW + 20 * DAY)

    out = run("end", str(account.pk))

    subscription = BackupSubscription.objects.get(account=account)
    assert subscription.ends_at == NOW
    assert subscription.started_at == NOW - 60 * DAY
    assert subscription.quota_bytes == 5 * GIB
    assert evaluate(subscription, NOW) == Entitlement(Scope.BACKUP_RO, 0)
    assert "backup:ro" in out


def test_end_closes_an_open_ended_subscription():
    account = subscribed(ends_at=None)

    run("end", str(account.pk))

    assert BackupSubscription.objects.get(account=account).ends_at == NOW


@pytest.mark.parametrize("ago", [timedelta(0), 10 * DAY])
def test_end_does_not_move_an_end_that_already_happened(ago):
    account = subscribed(ends_at=NOW - ago)

    refused("já terminou", "end", str(account.pk))


def test_end_without_subscription_is_refused():
    account = Account.objects.create()

    refused("sem assinatura", "end", str(account.pk))


def test_a_closed_account_is_only_reactivated_on_request():
    account = subscribed(ends_at=NOW - 30 * DAY)
    assert evaluate(BackupSubscription.objects.get(account=account), NOW) is Denial.CLOSED

    refused(
        "--reactivate-closed",
        "grant",
        str(account.pk),
        "--until",
        "2027-01-31",
        "--quota-gib",
        "10",
    )
    grant(account, "2027-01-31", "10", "--reactivate-closed")

    assert rows() == [(account.pk, NOW - 60 * DAY, END_OF_JANUARY, 10 * GIB)]


def test_an_account_still_in_retention_is_renewed_without_the_flag():
    account = subscribed(ends_at=NOW - 30 * DAY + MINUTE)

    grant(account)

    assert BackupSubscription.objects.get(account=account).ends_at == END_OF_JANUARY


def test_show_reports_without_writing():
    account = subscribed(ends_at=NOW - DAY)
    before = rows()

    out = run("show", str(account.pk))

    assert "5 GiB" in out
    assert "fim 2027-01-09 09:00 (America/Sao_Paulo)" in out
    assert "próximo token: backup:ro, 0 GiB" in out
    assert "2 h" not in out
    assert rows() == before


@pytest.mark.parametrize(
    ("ends_at", "expected"),
    [(None, "sem fim"), (NOW - 40 * DAY, "encerrada")],
)
def test_show_names_the_open_ended_and_the_closed(ends_at, expected):
    account = subscribed(ends_at=ends_at)

    assert expected in run("show", str(account.pk))


def test_show_without_subscription_says_so():
    account = Account.objects.create()

    assert "sem assinatura" in run("show", str(account.pk))
    assert rows() == []


@pytest.mark.parametrize(("until", "quota"), [("2027-01-30", "10"), ("2027-01-31", "9")])
def test_a_reduction_only_happens_with_the_flag(until, quota):
    account = subscribed(ends_at=END_OF_JANUARY, quota=10 * GIB)

    refused("--reduce", "grant", str(account.pk), "--until", until, "--quota-gib", quota)
    grant(account, until, quota, "--reduce")

    subscription = BackupSubscription.objects.get(account=account)
    assert subscription.quota_bytes == int(quota) * GIB
    assert subscription.ends_at.astimezone(backup_subscription.ZONE).day == (
        31 if until == "2027-01-30" else 1
    )


def test_the_same_date_and_quota_is_not_a_reduction():
    account = subscribed(ends_at=END_OF_JANUARY, quota=10 * GIB)

    grant(account)

    assert rows() == [(account.pk, NOW - 60 * DAY, END_OF_JANUARY, 10 * GIB)]


@pytest.mark.parametrize(
    ("moment", "last_accepted", "first_refused"),
    [
        (NOW, "2028-02-14", "2028-02-15"),
        # 22:00 de 09/01 em São Paulo, já dia 10 em UTC.
        (datetime(2027, 1, 10, 1, 0, tzinfo=UTC), "2028-02-13", "2028-02-14"),
    ],
)
def test_the_last_paid_day_is_at_most_400_days_away(clock, moment, last_accepted, first_refused):
    clock(moment)
    account = Account.objects.create()

    refused("400 dias", "grant", str(account.pk), "--until", first_refused, "--quota-gib", "1")
    grant(account, last_accepted)

    assert BackupSubscription.objects.filter(account=account).count() == 1


def test_a_last_paid_day_that_just_ended_is_refused(clock):
    # 00:00 de 10/01 em São Paulo: o fim de quem pagou até 09/01 é exatamente agora.
    clock(datetime(2027, 1, 10, 3, 0, tzinfo=UTC))
    account = Account.objects.create()

    refused("passado", "grant", str(account.pk), "--until", "2027-01-09", "--quota-gib", "1")


def test_grant_shows_what_was_there_before():
    account = subscribed(ends_at=END_OF_JANUARY, quota=10 * GIB)

    before, after = grant(account, "2027-02-28", "20").splitlines()

    assert before.startswith("antes: ")
    assert "10 GiB, último dia pago 2027-01-31" in before
    assert after.startswith("agora: ")
    assert "20 GiB, último dia pago 2027-02-28" in after


def test_a_first_grant_shows_there_was_nothing():
    before, after = grant(Account.objects.create()).splitlines()

    assert before.startswith("antes: ")
    assert "sem assinatura" in before
    assert after.startswith("agora: ")


def test_end_shows_the_date_it_replaced_and_warns_about_issued_tokens():
    account = subscribed(ends_at=END_OF_JANUARY)

    before, after, warning = run("end", str(account.pk)).splitlines()

    assert "último dia pago 2027-01-31" in before
    assert "fim 2027-01-10 09:00 (America/Sao_Paulo)" in after
    assert warning == "um token já emitido ainda grava por até cerca de 2 h"


@pytest.mark.parametrize(
    ("until", "quota", "warns"),
    [("2027-01-31", "9", True), ("2027-01-30", "10", False), ("2027-01-31", "11", False)],
)
def test_only_a_smaller_quota_warns_about_issued_tokens(until, quota, warns):
    account = subscribed(ends_at=END_OF_JANUARY, quota=10 * GIB)

    out = grant(account, until, quota, "--reduce")

    assert ("um token já emitido ainda grava por até cerca de 2 h" in out) is warns


def test_the_reactivation_flag_is_not_accepted_abbreviated():
    account = subscribed(ends_at=NOW - 40 * DAY)
    args = ["grant", str(account.pk), "--until", "2027-01-31", "--quota-gib", "10"]

    refused("unrecognized arguments: --r", *args, "--r")


@pytest.mark.parametrize(
    ("args", "missing"),
    [
        ([], "action"),
        (["show"], "account_id"),
        (["grant", "ACCOUNT", "--quota-gib", "10"], "--until"),
        (["grant", "ACCOUNT", "--until", "2027-01-31"], "--quota-gib"),
    ],
)
def test_nothing_is_granted_without_every_argument(args, missing):
    account = subscribed(ends_at=NOW + DAY)

    refused(missing, *[str(account.pk) if arg == "ACCOUNT" else arg for arg in args])


@pytest.mark.parametrize(("action", "locks"), [("grant", True), ("end", True), ("show", False)])
def test_writers_lock_the_account_before_reading_the_clock(monkeypatch, action, locks):
    account = subscribed(ends_at=NOW + DAY)
    extra = ["--until", "2027-01-31", "--quota-gib", "10"] if action == "grant" else []
    queries_before_clock = []

    with CaptureQueriesContext(connection) as captured:

        def clock():
            queries_before_clock.extend(query["sql"] for query in captured.captured_queries)
            return NOW

        monkeypatch.setattr(backup_subscription, "clock", clock)
        run(action, str(account.pk), *extra)

    locked = [i for i, sql in enumerate(queries_before_clock) if "FOR NO KEY UPDATE" in sql]
    read = [i for i, sql in enumerate(queries_before_clock) if "backupsubscription" in sql]
    assert bool(locked) is locks
    assert read
    # A assinatura lida antes da trava decidiria a redução sobre um dado velho.
    assert not locks or locked[0] < read[0]
