"""O e-mail de aviso a cada computador conectado (ADR 0011, itens 8 e 12a)."""

import logging
from datetime import timedelta
from smtplib import SMTPRecipientsRefused

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from test_code_exchange import (
    CODE,
    DEVICE,
    NOW,
    OTHER_CODE,
    account,
    device,
    exchange,
    issued_code,
)
from test_settings import complete_env, load_settings
from test_token_endpoint import refused_with

from apps.oauth.exchange import MAX_DEVICES, Denied, Issued, redeem
from apps.oauth.models import AuthorizationCode, DeviceCredential, IssueNotice
from apps.oauth.notices import send_pending
from apps.oauth.renewal import hash_token

pytestmark = pytest.mark.django_db

EMAIL = "pessoa@example.com"
ORIGIN = "https://conta.invalid"
SUBJECT = "Um computador foi conectado à sua conta Arven"
# 12:00 UTC é 09:00 em São Paulo.
BODY = (
    "Um computador foi conectado à sua conta Arven em 10/01/2027 09:00. "
    "Se foi você, não precisa fazer nada. "
    f"Se não foi, desconecte-o em {ORIGIN}/devices e troque a sua senha."
)
SECOND = timedelta(seconds=1)
RETRY = timedelta(minutes=10)
GIVE_UP = timedelta(hours=24)


@pytest.fixture(autouse=True)
def origin(settings):
    settings.PORTAL_ORIGIN = ORIGIN


def swap(code=CODE, device_id=DEVICE, now=NOW):
    return redeem(hash_token(code), device_id, clock=lambda: now)


def pending(email=EMAIL, created_at=NOW, **fields):
    return IssueNotice.objects.create(email=email, created_at=created_at, **fields)


def at(moment):
    return lambda: moment


def failing(monkeypatch, error, only=None):
    """`send_mail` passa a falhar, para todos ou para um endereço. Devolve quem foi tentado."""
    tried = []
    real = mail.send_mail

    def send(subject, message, from_email, recipients, **kwargs):
        tried.extend(recipients)
        if only is None or only in recipients:
            raise error
        return real(subject, message, from_email, recipients, **kwargs)

    monkeypatch.setattr(mail, "send_mail", send)
    return tried


def test_an_exchange_queues_a_notice_to_the_account_email():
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
    assert mail.outbox == []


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


@pytest.mark.parametrize("full", [True, False])
def test_a_refused_exchange_queues_nothing(full):
    owner = account(subscribed=full)
    if full:
        for number in range(MAX_DEVICES):
            device(owner, number, used_at=NOW)
    issued_code(owner, created_at=NOW)

    assert isinstance(swap(), Denied)

    assert IssueNotice.objects.count() == 0


def test_an_account_without_email_gets_no_credential(client, signing_key):
    owner = account()
    owner.email = ""
    owner.save(update_fields=["email"])
    code = issued_code(owner)

    assert refused_with(exchange(client), 400, "invalid_grant")

    code.refresh_from_db()
    assert code.used_at is not None
    assert DeviceCredential.objects.count() == 0
    assert IssueNotice.objects.count() == 0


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


@pytest.mark.parametrize(
    "error",
    [
        SMTPRecipientsRefused({EMAIL: (550, b"no such user")}),
        OSError(f"cannot reach the server for {EMAIL}"),
        ValueError(f"invalid address {EMAIL}"),
    ],
)
def test_a_failed_send_keeps_the_notice_and_logs_no_address(monkeypatch, caplog, error):
    notice = pending()
    failing(monkeypatch, error)
    caplog.set_level(logging.DEBUG)

    assert send_pending(at(NOW)) == 1

    notice.refresh_from_db()
    assert notice.attempted_at == NOW
    assert type(error).__name__ in caplog.text
    assert f"notice {notice.pk}" in caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize(
    ("later", "tried_again"), [(RETRY - SECOND, False), (RETRY, True), (RETRY + SECOND, True)]
)
def test_a_failed_notice_waits_ten_minutes(monkeypatch, later, tried_again):
    pending(attempted_at=NOW)
    tried = failing(monkeypatch, OSError("down"))

    send_pending(at(NOW + later))

    assert tried == ([EMAIL] if tried_again else [])


@pytest.mark.parametrize(("age", "kept"), [(GIVE_UP - SECOND, 1), (GIVE_UP, 0)])
def test_a_notice_is_given_up_after_a_day_of_failure(monkeypatch, caplog, age, kept):
    notice = pending(created_at=NOW - age)
    failing(monkeypatch, OSError("down"))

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


def test_one_failure_does_not_stop_the_others(monkeypatch, mailoutbox):
    pending("ruim@example.com", created_at=NOW - SECOND)
    pending()
    failing(monkeypatch, ValueError("bad"), only="ruim@example.com")

    assert send_pending(at(NOW)) == 1

    assert [message.to for message in mailoutbox] == [[EMAIL]]
    assert [notice.email for notice in IssueNotice.objects.all()] == ["ruim@example.com"]


def test_the_mark_is_the_time_of_each_send(monkeypatch):
    first = pending("um@example.com", created_at=NOW - SECOND)
    second = pending("dois@example.com")
    failing(monkeypatch, OSError("down"))
    ticks = iter(NOW + n * SECOND for n in range(100))

    send_pending(lambda: next(ticks))

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.attempted_at < second.attempted_at


def test_the_command_refuses_to_run_without_its_mailer(mailoutbox):
    pending()

    with pytest.raises(CommandError, match="config.settings_notices"):
        call_command("send_notices")

    assert mailoutbox == []
    assert IssueNotice.objects.count() == 1


LOCMEM = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}


def test_the_command_sends_what_is_pending(settings, mailoutbox):
    settings.MAILERS = LOCMEM
    pending()

    call_command("send_notices")

    assert len(mailoutbox) == 1
    assert IssueNotice.objects.count() == 0


def test_the_command_fails_when_a_send_fails(settings, monkeypatch):
    settings.MAILERS = LOCMEM
    pending()
    failing(monkeypatch, OSError("down"))

    with pytest.raises(CommandError, match="1"):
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
        "30",
        "avisos@example.com",
    ], result.stderr


def test_the_notice_settings_do_not_start_without_each_smtp_variable():
    env = {**complete_env(), **SMTP}

    wrong = []
    for name in SMTP:
        result = notices_settings({key: value for key, value in env.items() if key != name})
        if result.returncode == 0 or f"missing environment variable {name}" not in result.stderr:
            wrong.append(name)

    assert not wrong, wrong
