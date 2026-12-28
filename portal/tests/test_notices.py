"""O e-mail de aviso a cada computador conectado (ADR 0011, itens 8 e 12a)."""

import logging
import threading
import traceback
from datetime import timedelta
from smtplib import (
    SMTPAuthenticationError,
    SMTPDataError,
    SMTPNotSupportedError,
    SMTPRecipientsRefused,
    SMTPSenderRefused,
    SMTPServerDisconnected,
)

import pytest
from django.core.mail.backends import locmem
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.db.models import QuerySet
from test_code_exchange import (
    CODE,
    DEVICE,
    NOW,
    OTHER_CODE,
    _wait_for_blocked,
    account,
    device,
    exchange,
    issued_code,
    live,
)
from test_settings import complete_env, load_settings
from test_token_endpoint import refused_with

from apps.accounts.models import Account
from apps.oauth.exchange import MAX_DEVICES, Denied, Issued, redeem
from apps.oauth.models import AuthorizationCode, DeviceCredential, IssueNotice
from apps.oauth.notices import MailUnavailable, send_pending
from apps.oauth.renewal import hash_token

pytestmark = pytest.mark.django_db

EMAIL = "pessoa@example.com"
ORIGIN = "https://conta.invalid"
SUBJECT = "Um computador foi conectado à sua conta Arven"
# 12:00 UTC é 09:00 em São Paulo.
BODY = (
    "Um computador foi conectado à sua conta Arven em 10/01/2027 09:00. "
    "Se foi você, não precisa fazer nada. "
    f"Se não foi, troque a sua senha e depois use Desconectar todos em {ORIGIN}/devices."
)
SECOND = timedelta(seconds=1)
RETRY = timedelta(minutes=10)
GIVE_UP = timedelta(hours=24)
LOCMEM = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}


def rcpt(code):
    return SMTPRecipientsRefused({EMAIL: (code, b"no")})


# Do aviso, e de vez: o servidor respondeu 5xx, ou o endereço não sai.
DEFINITIVE = [
    rcpt(550),
    rcpt(500),
    SMTPDataError(554, f"rejected {EMAIL}".encode()),
    SMTPNotSupportedError(f"SMTPUTF8 needed for {EMAIL}"),
    ValueError(f"invalid address {EMAIL}"),
]
# Do aviso, por enquanto: cota, caixa cheia, tente depois.
TEMPORARY = [rcpt(450), rcpt(499), SMTPDataError(454, b"quota exceeded")]
# A conexão caiu durante o envio.
DROPS = [
    SMTPServerDisconnected(f"lost while sending to {EMAIL}"),
    TimeoutError(f"timed out sending to {EMAIL}"),
    OSError(f"cannot reach the server for {EMAIL}"),
]
# Do servidor ou da configuração: valem para todos os avisos.
CLOSED_DOORS = [
    SMTPSenderRefused(550, b"no", "avisos@example.com"),
    rcpt(421),
    SMTPDataError(421, b"closing"),
    RuntimeError(f"unexpected, with {EMAIL}"),
]


@pytest.fixture(autouse=True)
def configured(settings):
    settings.PORTAL_ORIGIN = ORIGIN
    settings.MAILERS = LOCMEM


def swap(code=CODE, device_id=DEVICE, now=NOW):
    return redeem(hash_token(code), device_id, clock=lambda: now)


def pending(email=EMAIL, created_at=NOW, **fields):
    return IssueNotice.objects.create(email=email, created_at=created_at, **fields)


def at(moment):
    return lambda: moment


def during_send(monkeypatch, action):
    """`action(endereço)` roda no meio de cada envio. Devolve quem foi tentado."""
    tried = []
    real = locmem.EmailBackend.send_messages

    def send(self, messages):
        [message] = messages
        [address] = message.to
        tried.append(address)
        action(address)
        return real(self, messages)

    monkeypatch.setattr(locmem.EmailBackend, "send_messages", send)
    return tried


def failing(monkeypatch, error, only=None):
    """O envio passa a falhar, para todos ou para um endereço."""

    def fail(address):
        if only in (None, address):
            raise error

    return during_send(monkeypatch, fail)


def unreachable(monkeypatch, error):
    def open_(self):
        raise error

    monkeypatch.setattr(locmem.EmailBackend, "open", open_)


def test_an_exchange_queues_a_notice_to_the_account_email(mailoutbox):
    owner = account()
    issued_code(owner, created_at=NOW)

    assert isinstance(swap(), Issued)

    [notice] = IssueNotice.objects.all()
    [credential] = DeviceCredential.objects.all()
    assert (notice.email, notice.created_at, notice.attempted_at) == (
        EMAIL,
        credential.created_at,
        None,
    )
    assert notice.created_at == NOW
    assert mailoutbox == []


def test_reconnecting_the_same_computer_queues_another():
    owner = account()
    issued_code(owner, created_at=NOW)
    issued_code(owner, code=OTHER_CODE, created_at=NOW)

    assert isinstance(swap(), Issued)
    assert isinstance(swap(OTHER_CODE), Issued)

    assert IssueNotice.objects.count() == 2


def test_a_reused_code_queues_nothing_more():
    owner = account()
    issued_code(owner, created_at=NOW)
    assert isinstance(swap(), Issued)

    assert swap() is Denied.INVALID

    assert IssueNotice.objects.count() == 1


@pytest.mark.parametrize(
    ("subscribed", "denied"), [(True, Denied.DEVICE_LIMIT), (False, Denied.NO_ENTITLEMENT)]
)
def test_a_refused_exchange_queues_nothing(subscribed, denied):
    owner = account(subscribed=subscribed)
    if subscribed:
        for number in range(MAX_DEVICES):
            device(owner, number, used_at=NOW)
    issued_code(owner, created_at=NOW)

    assert swap() is denied

    assert IssueNotice.objects.count() == 0


def test_an_account_without_email_gets_no_credential_and_keeps_the_old_one(client, signing_key):
    owner = account()
    owner.email = ""
    owner.save(update_fields=["email"])
    old = device(owner, 0, device_id=DEVICE)
    code = issued_code(owner)

    assert refused_with(exchange(client), 400, "invalid_grant")

    code.refresh_from_db()
    assert code.used_at is not None
    assert [row.pk for row in live(owner)] == [old.pk]
    assert DeviceCredential.objects.count() == 1
    assert IssueNotice.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_an_email_erased_while_the_exchange_waits_is_seen():
    owner = account()
    issued_code(owner)
    outcomes = []

    def run():
        try:
            outcomes.append(redeem(hash_token(CODE), DEVICE))
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        Account.objects.select_for_update().get(pk=owner.pk)
        thread.start()
        blocked = _wait_for_blocked(1, 3)
        Account.objects.filter(pk=owner.pk).update(email="")
    thread.join(15)

    assert blocked
    assert outcomes == [Denied.INVALID]


def test_no_credential_is_born_without_its_notice(monkeypatch):
    owner = account()
    code = issued_code(owner, created_at=NOW)

    def boom(**kwargs):
        raise RuntimeError("a fila falhou")

    monkeypatch.setattr(IssueNotice.objects, "create", boom)
    with pytest.raises(RuntimeError):
        swap()

    code.refresh_from_db()
    assert code.used_at is None
    assert DeviceCredential.objects.count() == 0


def test_a_pending_notice_is_sent_and_removed(mailoutbox, settings):
    pending()

    assert send_pending(at(NOW)) == 0

    [message] = mailoutbox
    assert (message.subject, message.body) == (SUBJECT, BODY)
    assert message.to == [EMAIL]
    assert message.from_email == settings.DEFAULT_FROM_EMAIL
    assert IssueNotice.objects.count() == 0


def test_the_name_of_the_computer_is_not_in_the_email(mailoutbox):
    owner = account()
    issued_code(owner, created_at=NOW)
    AuthorizationCode.objects.update(label="Ligue para evil.example")
    assert isinstance(swap(), Issued)
    assert DeviceCredential.objects.get().label == "Ligue para evil.example"

    send_pending(at(NOW))

    [message] = mailoutbox
    assert "evil" not in message.subject + message.body


@pytest.mark.parametrize("error", DEFINITIVE + TEMPORARY)
def test_a_refused_send_keeps_the_notice_and_logs_no_address(monkeypatch, caplog, error):
    notice = pending()
    failing(monkeypatch, error)
    caplog.set_level(logging.DEBUG)

    assert send_pending(at(NOW)) == 1

    notice.refresh_from_db()
    assert notice.attempted_at == NOW
    assert type(error).__name__ in caplog.text
    assert f"notice {notice.pk}" in caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize("error", DROPS + CLOSED_DOORS)
def test_a_failing_server_stops_the_run(monkeypatch, caplog, error):
    old = pending(created_at=NOW - 3 * GIVE_UP)
    pending("dois@example.com")
    tried = failing(monkeypatch, error)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(MailUnavailable) as raised:
        send_pending(at(NOW))

    assert str(raised.value) == type(error).__name__
    assert raised.value.__suppress_context__
    assert tried == [EMAIL]
    assert IssueNotice.objects.count() == 2
    old.refresh_from_db()
    assert old.attempted_at == NOW
    assert type(error).__name__ in caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize(
    "error", [SMTPAuthenticationError(535, b"bad password"), OSError("unreachable")]
)
def test_a_server_that_cannot_be_reached_leaves_the_queue_untouched(monkeypatch, error):
    old = pending(created_at=NOW - 3 * GIVE_UP)
    unreachable(monkeypatch, error)

    with pytest.raises(MailUnavailable) as raised:
        send_pending(at(NOW))

    assert str(raised.value) == type(error).__name__
    assert raised.value.__suppress_context__
    old.refresh_from_db()
    assert old.attempted_at is None


def test_an_empty_queue_does_not_connect(monkeypatch):
    unreachable(monkeypatch, OSError("unreachable"))

    assert send_pending(at(NOW)) == 0


@pytest.mark.parametrize("error", [None, ValueError("bad"), OSError("down")])
def test_the_connection_is_closed_after_the_run(monkeypatch, error):
    pending()
    closed = []
    monkeypatch.setattr(locmem.EmailBackend, "close", lambda self: closed.append(True))
    if error:
        failing(monkeypatch, error)

    try:
        send_pending(at(NOW))
    except MailUnavailable:
        pass

    assert closed == [True]


@pytest.mark.parametrize(
    ("later", "tried_again"), [(RETRY - SECOND, False), (RETRY, True), (RETRY + SECOND, True)]
)
def test_a_failed_notice_waits_ten_minutes(monkeypatch, later, tried_again):
    pending(attempted_at=NOW)
    tried = failing(monkeypatch, ValueError("bad"))

    send_pending(at(NOW + later))

    assert tried == ([EMAIL] if tried_again else [])


def test_a_notice_never_tried_goes_first(monkeypatch):
    pending("velho@example.com", created_at=NOW - GIVE_UP, attempted_at=NOW - RETRY)
    pending()
    tried = during_send(monkeypatch, lambda address: None)

    send_pending(at(NOW))

    assert tried == [EMAIL, "velho@example.com"]


def test_among_the_tried_the_longest_waiting_goes_first(monkeypatch):
    pending("velho@example.com", created_at=NOW - GIVE_UP, attempted_at=NOW - RETRY)
    pending(attempted_at=NOW - 2 * RETRY)
    tried = during_send(monkeypatch, lambda address: None)

    send_pending(at(NOW))

    assert tried == [EMAIL, "velho@example.com"]


@pytest.mark.parametrize("taken", ["marked", "gone"])
def test_a_notice_another_run_took_meanwhile_is_not_sent(monkeypatch, mailoutbox, taken):
    pending("um@example.com", created_at=NOW - SECOND)
    second = pending("dois@example.com")
    row = IssueNotice.objects.filter(pk=second.pk)

    def other_run(address):
        if taken == "marked":
            row.update(attempted_at=NOW)
        else:
            row.delete()

    during_send(monkeypatch, other_run)

    send_pending(at(NOW))

    assert [message.to for message in mailoutbox] == [["um@example.com"]]


@pytest.mark.django_db(transaction=True)
def test_no_transaction_is_open_while_sending(monkeypatch):
    pending()
    seen = []
    during_send(monkeypatch, lambda address: seen.append(connection.in_atomic_block))

    send_pending(at(NOW))

    assert seen == [False]


def tried_before(age=GIVE_UP, email=EMAIL):
    return pending(email, created_at=NOW - age, attempted_at=NOW - RETRY)


def run_once():
    try:
        send_pending(at(NOW))
    except MailUnavailable:
        pass


@pytest.mark.parametrize("error", DROPS)
def test_a_dropped_connection_gives_up_only_on_the_old_notice_in_flight(monkeypatch, error):
    tried_before()
    tried_before(email="dois@example.com")
    failing(monkeypatch, error)

    with pytest.raises(MailUnavailable):
        send_pending(at(NOW))

    assert [notice.email for notice in IssueNotice.objects.all()] == ["dois@example.com"]


@pytest.mark.parametrize("error", DROPS)
def test_a_dropped_connection_keeps_a_recent_notice(monkeypatch, error):
    tried_before(GIVE_UP - SECOND)
    failing(monkeypatch, error)

    run_once()

    assert IssueNotice.objects.count() == 1


@pytest.mark.parametrize("reply", [None, rcpt(452), rcpt(550)])
def test_a_server_that_hangs_up_after_replying_does_not_cost_the_next_notice(
    monkeypatch, mailoutbox, reply
):
    tried_before(GIVE_UP + SECOND, email="um@example.com")
    tried_before()
    real = locmem.EmailBackend.send_messages

    def send(self, messages):
        # Como o `smtplib`: a mesma conexão só descobre o fechamento no envio seguinte.
        if getattr(self, "hung_up", False):
            raise SMTPServerDisconnected("gone")
        self.hung_up = True
        if reply and messages[0].to == ["um@example.com"]:
            raise reply
        return real(self, messages)

    monkeypatch.setattr(locmem.EmailBackend, "send_messages", send)

    run_once()

    assert [message.to for message in mailoutbox][-1] == [EMAIL]


def test_a_notice_taken_while_connecting_is_not_sent(monkeypatch, mailoutbox):
    row = IssueNotice.objects.filter(pk=pending().pk)
    monkeypatch.setattr(locmem.EmailBackend, "open", lambda self: row.update(attempted_at=NOW))

    assert send_pending(at(NOW)) == 0

    assert mailoutbox == []


def test_the_mark_is_taken_after_the_connection_opens(monkeypatch):
    notice = pending()
    opened = []
    monkeypatch.setattr(locmem.EmailBackend, "open", lambda self: opened.append(True))
    failing(monkeypatch, ValueError("bad"))

    send_pending(lambda: NOW + (RETRY if opened else timedelta(0)))

    notice.refresh_from_db()
    assert notice.attempted_at == NOW + RETRY


def test_a_notice_still_waiting_does_not_connect(monkeypatch):
    pending(attempted_at=NOW)
    unreachable(monkeypatch, OSError("unreachable"))

    assert send_pending(at(NOW)) == 0


@pytest.mark.parametrize("error", CLOSED_DOORS + TEMPORARY)
def test_neither_the_server_nor_a_temporary_refusal_gives_up(monkeypatch, error):
    tried_before(age=3 * GIVE_UP)
    failing(monkeypatch, error)

    run_once()

    assert IssueNotice.objects.count() == 1


@pytest.mark.parametrize("error", DEFINITIVE + DROPS)
def test_the_first_attempt_never_gives_up(monkeypatch, error):
    pending(created_at=NOW - 3 * GIVE_UP)
    failing(monkeypatch, error)

    run_once()

    assert IssueNotice.objects.count() == 1


@pytest.mark.parametrize("error", TEMPORARY)
def test_a_temporary_refusal_does_not_stop_the_others(monkeypatch, mailoutbox, error):
    pending("ruim@example.com", created_at=NOW - SECOND)
    pending()
    failing(monkeypatch, error, only="ruim@example.com")

    assert send_pending(at(NOW)) == 1

    assert [message.to for message in mailoutbox] == [[EMAIL]]


def test_a_failing_database_does_not_take_the_address_to_the_traceback(monkeypatch):
    tried_before()
    failing(monkeypatch, rcpt(550))

    def boom(self):
        raise RuntimeError("o banco caiu")

    monkeypatch.setattr(QuerySet, "delete", boom)

    with pytest.raises(RuntimeError) as raised:
        send_pending(at(NOW))

    assert EMAIL not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("error", DEFINITIVE)
@pytest.mark.parametrize(("age", "kept"), [(GIVE_UP - SECOND, 1), (GIVE_UP, 0)])
def test_a_refused_notice_is_given_up_after_a_day(monkeypatch, caplog, error, age, kept):
    notice = tried_before(age)
    failing(monkeypatch, error)

    assert send_pending(at(NOW)) == 1

    assert IssueNotice.objects.count() == kept
    given_up = [r for r in caplog.records if "given up" in r.getMessage()]
    assert len(given_up) == 1 - kept
    if not kept:
        assert given_up[0].levelno == logging.ERROR
        assert f"notice {notice.pk}" in given_up[0].getMessage()
        assert EMAIL not in caplog.text


def test_an_old_notice_that_can_be_sent_is_sent(mailoutbox):
    pending(created_at=NOW - 3 * GIVE_UP)

    assert send_pending(at(NOW)) == 0

    assert len(mailoutbox) == 1
    assert IssueNotice.objects.count() == 0


def test_one_refusal_does_not_stop_the_others(monkeypatch, mailoutbox):
    pending("ruim@example.com", created_at=NOW - SECOND)
    pending()
    failing(monkeypatch, ValueError("bad"), only="ruim@example.com")

    assert send_pending(at(NOW)) == 1

    assert [message.to for message in mailoutbox] == [[EMAIL]]
    assert [notice.email for notice in IssueNotice.objects.all()] == ["ruim@example.com"]


def test_the_mark_is_the_time_of_each_send(monkeypatch):
    first = pending("um@example.com", created_at=NOW - SECOND)
    second = pending("dois@example.com")
    failing(monkeypatch, ValueError("bad"))
    ticks = iter(NOW + n * SECOND for n in range(100))

    send_pending(lambda: next(ticks))

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.attempted_at < second.attempted_at


def test_the_command_refuses_to_run_without_its_mailer(settings, mailoutbox):
    del settings.MAILERS
    pending()

    with pytest.raises(CommandError, match="config.settings_notices"):
        call_command("send_notices")

    assert mailoutbox == []
    assert IssueNotice.objects.count() == 1


def test_the_command_sends_what_is_pending(mailoutbox):
    pending()

    call_command("send_notices")

    assert len(mailoutbox) == 1
    assert IssueNotice.objects.count() == 0


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ValueError("bad"), "avisos não enviados: 1"),
        (OSError("down"), "servidor de e-mail indisponível: OSError"),
    ],
)
def test_the_command_fails_when_a_send_fails(monkeypatch, error, message):
    pending()
    failing(monkeypatch, error)

    with pytest.raises(CommandError, match=message):
        call_command("send_notices")

    assert IssueNotice.objects.count() == 1


SMTP = {
    "ARVEN_PORTAL_SMTP_HOST": "smtp.example.com",
    "ARVEN_PORTAL_SMTP_PORT": "587",
    "ARVEN_PORTAL_SMTP_USER": "portal",
    "ARVEN_PORTAL_SMTP_PASSWORD": "segredo",
    "ARVEN_PORTAL_MAIL_FROM": "avisos@example.com",
}
SHOW = (
    "import django; django.setup(); "
    "from django.conf import settings; from django.core import mail; "
    "m = mail.mailers.default; "
    "print(m.host, m.port, m.username, m.password, m.use_tls, m.use_ssl, m.timeout, "
    "settings.DEFAULT_FROM_EMAIL)"
)


def notices_settings(env):
    return load_settings({**env, "DJANGO_SETTINGS_MODULE": "config.settings_notices"}, SHOW)


def test_the_notice_settings_use_starttls_and_the_configured_server():
    result = notices_settings({**complete_env(), **SMTP})

    assert result.stdout.split() == [
        "smtp.example.com",
        "587",
        "portal",
        "segredo",
        "True",
        "False",
        "60",
        "Arven",
        "<avisos@example.com>",
    ], result.stderr


@pytest.mark.parametrize(
    "value",
    [
        "Arven, Avisos <avisos@example.com>",
        "avisos@example.com;",
        "Arven avisos@example.com",
        "a..b@example.com",
        "avisos@localhost",
    ],
)
def test_the_notice_settings_refuse_a_sender_that_is_not_a_plain_address(value):
    result = notices_settings({**complete_env(), **SMTP, "ARVEN_PORTAL_MAIL_FROM": value})

    assert result.returncode != 0
    assert "ARVEN_PORTAL_MAIL_FROM must be a plain e-mail address" in result.stderr


def test_the_notice_settings_do_not_start_without_each_smtp_variable():
    env = {**complete_env(), **SMTP}

    wrong = []
    for name in SMTP:
        result = notices_settings({key: value for key, value in env.items() if key != name})
        if result.returncode == 0 or f"missing environment variable {name}" not in result.stderr:
            wrong.append(name)

    assert not wrong, wrong


def test_the_notice_settings_do_not_start_with_the_signing_key():
    env = {**complete_env(), **SMTP, "ARVEN_PORTAL_SIGNING_KEY_FILE": "/run/secrets/key"}

    result = notices_settings(env)

    assert result.returncode != 0
    assert "ARVEN_PORTAL_SIGNING_KEY_FILE must not be set" in result.stderr
