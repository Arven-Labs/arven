"""Os aparelhos conectados e o "Desconectar todos" (ADR 0011, itens 6 e 8)."""

import re
import threading
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone
from test_authorize import DEVICE, connect, provider, returned, signed, subscribe, url  # noqa: F401
from test_code_exchange import CHALLENGE, VERIFIER, _wait_for_blocked, exchange_form
from test_login import enter, get
from test_token_endpoint import DAY, answer, post

from apps.accounts.models import Account
from apps.oauth import devices
from apps.oauth.exchange import issue_code
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import Refusal, Renewed, hash_token, renew

pytestmark = pytest.mark.django_db

REDIRECT = "http://127.0.0.1:1/callback"
LIST = "/devices"
ALL = "/devices/disconnect-all"
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
WARNING = (
    "Um aparelho desconectado precisa conectar de novo pelo Anchor. "
    "O acesso já liberado pode durar pouco mais de 2 horas."
)
EMPTY = "Nenhum aparelho conectado."
QUESTION = (
    "Desconectar todos os aparelhos? "
    "Os outros navegadores com sua conta aberta no portal também saem."
)
ONE_BUTTON = "<button>Desconectar</button>"
ALL_BUTTON = "<button>Desconectar todos</button>"
BACK = '<a href="/devices">Voltar</a>'
LINK = '<a href="/devices">Aparelhos conectados</a>'


def token(number):
    return f"{number}" * 43


def device(account, number, **fields):
    values = {"created_at": timezone.now() - 10 * DAY, "last_used_at": timezone.now() - DAY}
    return DeviceCredential.objects.create(
        account=account,
        device_id=f"{number:032x}",
        token_hash=hash_token(token(number)),
        **(values | fields),
    )


def send(client, path, data=None):
    return client.post(path, data or {}, secure=True)


def body(response):
    assert response.status_code == 200, (response.status_code, response.get("Location"))
    return response.content.decode()


def goes_to(response, path):
    assert response.status_code == 302, response.status_code
    assert response["Location"] == path


def revoked():
    rows = DeviceCredential.objects.filter(revoked_at__isnull=False)
    return set(rows.values_list("pk", flat=True))


def field(row):
    return f'<input type="hidden" name="credential" value="{row.pk}">'


def shown(moment):
    return moment.astimezone(SAO_PAULO).strftime("%d/%m/%Y %H:%M")


def session_key(client):
    return client.cookies[settings.SESSION_COOKIE_NAME].value


@pytest.mark.parametrize("path", [LIST, ALL])
def test_who_did_not_sign_in_is_sent_to_the_login_and_changes_nothing(client, path):
    owner = Account.objects.create()
    row = device(owner, 1)

    goes_to(get(client, path), "/login")
    goes_to(send(client, path, {"credential": str(row.pk)}), "/login")

    assert revoked() == set()


def test_the_list_shows_only_the_active_devices_of_the_account(client, provider):  # noqa: F811
    account = signed(client, provider)
    older = device(account, 1, created_at=timezone.now() - 20 * DAY)
    newer = device(account, 2)
    gone = device(account, 3, revoked_at=timezone.now())
    idle = device(account, 4, last_used_at=timezone.now() - 91 * DAY)
    theirs = device(Account.objects.create(), 5)

    response = get(client, LIST)

    page = body(response)
    for row in (older, newer):
        assert field(row) in page
        line = f"Conectado em {shown(row.created_at)}. Último uso em {shown(row.last_used_at)}."
        assert line in page, line
    assert page.index(field(newer)) < page.index(field(older))
    for row in (gone, idle, theirs):
        assert field(row) not in page
    for row in (older, newer):
        assert row.device_id not in page and row.token_hash not in page
    assert page.count(ONE_BUTTON) == 2
    assert ALL_BUTTON in page and WARNING in page and EMPTY not in page
    assert response["Cache-Control"] == "no-store"
    assert response["Content-Security-Policy"] == (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )


def test_an_account_without_devices_is_told_so(client, provider):  # noqa: F811
    signed(client, provider)

    page = body(get(client, LIST))

    assert EMPTY in page and WARNING in page
    assert ONE_BUTTON not in page
    # Fica: é o único jeito de derrubar uma sessão do portal aberta em outro computador.
    assert ALL_BUTTON in page


def test_the_home_page_links_to_the_devices(client, provider):  # noqa: F811
    signed(client, provider)

    assert LINK in body(get(client, "/"))


def test_disconnecting_one_stops_its_renewal_and_keeps_the_other(client, provider):  # noqa: F811
    account = signed(client, provider)
    first, second = device(account, 1), device(account, 2)
    assert isinstance(renew(token(1), timezone.now()), Renewed)

    goes_to(send(client, LIST, {"credential": str(first.pk)}), LIST)

    assert revoked() == {first.pk}
    assert renew(token(1), timezone.now()) is Refusal.INVALID
    assert isinstance(renew(token(2), timezone.now()), Renewed)
    assert field(second) in body(get(client, LIST))


def test_the_device_of_another_account_is_not_disconnected(client, provider):  # noqa: F811
    signed(client, provider)
    theirs = device(Account.objects.create(), 1)

    goes_to(send(client, LIST, {"credential": str(theirs.pk)}), LIST)

    assert revoked() == set()


@pytest.mark.parametrize(
    "value",
    [None, "", "abc", "²", "-1", "{pk} ", "9" * 19, "9" * 5000, ["{pk}", "{pk}"]],
)
def test_a_malformed_choice_changes_nothing(client, provider, value):  # noqa: F811
    row = device(signed(client, provider), 1)
    if isinstance(value, list):
        value = [item.format(pk=row.pk) for item in value]
    elif value is not None:
        value = value.format(pk=row.pk)

    goes_to(send(client, LIST, {} if value is None else {"credential": value}), LIST)

    assert revoked() == set()


@pytest.mark.parametrize("path", [LIST, ALL])
def test_a_form_without_the_csrf_token_is_refused(provider, path):  # noqa: F811
    client = Client(enforce_csrf_checks=True)
    row = device(signed(client, provider), 1)

    # Com o `Origin` certo, quem recusa é a falta do token.
    response = client.post(
        path,
        {"credential": str(row.pk)},
        secure=True,
        headers={"origin": "https://testserver"},
    )

    assert response.status_code == 403
    assert revoked() == set()


def test_opening_the_confirmation_changes_nothing(client, provider):  # noqa: F811
    device(signed(client, provider), 1)

    page = body(get(client, ALL))

    assert QUESTION in page and ALL_BUTTON in page and BACK in page
    assert '<form method="post">' in page
    assert revoked() == set()


def test_disconnecting_all_revokes_every_credential_of_the_account_only(client, provider):  # noqa: F811
    account = signed(client, provider)
    mine = [
        device(account, 1),
        device(account, 2, last_used_at=timezone.now() - 91 * DAY),
    ]
    other = Account.objects.create()
    subscribe(other)
    device(other, 3)
    issue_code(
        other.id,
        timezone.now().timestamp(),
        DEVICE,
        CHALLENGE,
        REDIRECT,
        authenticated_at=timezone.now(),
    )

    goes_to(send(client, ALL), LIST)

    assert revoked() == {row.pk for row in mine}
    other.refresh_from_db()
    assert other.sessions_valid_after is None
    assert AuthorizationCode.objects.get(account=other).used_at is None
    assert EMPTY in body(get(client, LIST))


@pytest.mark.parametrize("path", [LIST, ALL])
def test_the_form_of_the_page_passes_the_csrf_check(provider, path):  # noqa: F811
    client = Client(enforce_csrf_checks=True)
    row = device(signed(client, provider), 1)
    response = get(client, path)
    # Com `no-referrer` o navegador manda `Origin: null`, e o formulário é recusado.
    assert response["Referrer-Policy"] == "same-origin"
    csrf = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', body(response))[1]

    sent = client.post(
        path,
        {"credential": str(row.pk), "csrfmiddlewaretoken": csrf},
        secure=True,
        headers={"origin": "https://testserver"},
    )

    goes_to(sent, LIST)
    assert revoked() == {row.pk}


def test_the_session_stays_when_the_cut_is_ahead_of_the_clock(client, provider):  # noqa: F811
    account = signed(client, provider)
    later = timezone.now() + timedelta(hours=1)
    Account.objects.filter(pk=account.pk).update(sessions_valid_after=later)
    current = client.session
    current["signed_in_at"] = later.timestamp() + 1
    current.save()

    goes_to(send(client, ALL), LIST)

    assert get(client, "/").status_code == 200


def test_a_login_started_before_the_cut_does_not_survive_it(client, provider):  # noqa: F811
    signed(client, provider)
    # Quem copiou o cookie começa um login nesta sessão e conhece o `state` dele.
    assert get(client, "/login").status_code == 302
    assert "oidc_pending" in client.session

    goes_to(send(client, ALL), LIST)

    assert "oidc_pending" not in client.session
    assert get(client, "/").status_code == 200


def test_signing_out_during_disconnect_all_is_not_undone(client, provider, monkeypatch):  # noqa: F811
    signed(client, provider)
    cut = devices.disconnect_all

    def cut_then_sign_out(account_id, signed_at, **kwargs):
        dropped = cut(account_id, signed_at, **kwargs)
        # "Sair" em outra aba, enquanto este pedido ainda está em andamento.
        Session.objects.all().delete()
        return dropped

    monkeypatch.setattr("apps.oauth.devices.disconnect_all", cut_then_sign_out)

    goes_to(send(client, ALL), LIST)

    assert not Session.objects.exists()
    goes_to(get(client, "/"), "/login")


def test_a_copied_cookie_stays_dead_if_the_key_change_fails(client, provider, monkeypatch):  # noqa: F811
    signed(client, provider)
    copied = Client()
    copied.cookies[settings.SESSION_COOKIE_NAME] = session_key(client)
    assert get(copied, "/").status_code == 200

    def fail(store):
        raise RuntimeError("o banco caiu entre gravar e trocar a chave")

    monkeypatch.setattr(SessionStore, "cycle_key", fail)
    client.raise_request_exception = False

    assert send(client, ALL).status_code == 500

    # A chave antiga nunca pode ganhar um `signed_at` posterior ao corte.
    goes_to(get(copied, "/"), "/login")


@pytest.mark.django_db(transaction=True)
def test_a_cut_made_while_waiting_for_the_account_stops_this_one():
    owner = Account.objects.create()
    row = device(owner, 1)
    signed_at = timezone.now().timestamp()
    outcomes = []

    def run():
        try:
            outcomes.append(
                devices.disconnect_all(owner.id, signed_at, authenticated_at=timezone.now())
            )
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        Account.objects.select_for_update(no_key=True).get(pk=owner.pk)
        thread.start()
        blocked = _wait_for_blocked(1, 3)
        # O corte de quem segura a trava: quem espera tem de relê-lo depois dela.
        Account.objects.filter(pk=owner.pk).update(sessions_valid_after=timezone.now())
    thread.join(15)

    assert blocked, outcomes
    assert outcomes == [None]
    row.refresh_from_db()
    assert row.revoked_at is None


def test_a_code_not_yet_exchanged_dies_with_disconnect_all(client, provider, signing_key):  # noqa: F811
    account = signed(client, provider)
    code = dict(returned(connect(client, account)))["code"]

    goes_to(send(client, ALL), LIST)
    form = exchange_form(
        code=code,
        redirect_uri="http://127.0.0.1:49152/callback",
        device_id=DEVICE,
        code_verifier=VERIFIER,
    )
    status, payload = answer(post(Client(), form))

    assert (status, payload.get("error")) == (400, "invalid_grant")
    assert not DeviceCredential.objects.exists()


def test_disconnect_all_ends_the_other_sessions_and_keeps_this_one(client, provider):  # noqa: F811
    account = signed(client, provider)
    other = Client()
    enter(other, provider)
    assert other.session["account_id"] == str(account.id)
    copied = Client()
    copied.cookies[settings.SESSION_COOKIE_NAME] = session_key(client)
    assert get(copied, "/").status_code == 200
    before = session_key(client)
    expires = Session.objects.get(session_key=before).expire_date

    goes_to(send(client, ALL), LIST)

    assert get(client, "/").status_code == 200
    goes_to(get(other, "/"), "/login")
    goes_to(get(copied, "/"), "/login")
    after = session_key(client)
    assert after != before
    assert Session.objects.get(session_key=after).expire_date == expires
    connect(other, account, url())
    assert not AuthorizationCode.objects.exists()


def test_a_dropped_session_disconnects_nothing(client, provider, monkeypatch):  # noqa: F811
    from apps.accounts import session

    account = signed(client, provider)
    device(account, 1)
    read_session = session.current_account

    def read_then_drop(request):
        # O corte de outra sessão entra entre a leitura da view e a trava.
        found = read_session(request)
        Account.objects.filter(pk=account.pk).update(sessions_valid_after=timezone.now())
        return found

    before = session_key(client)
    monkeypatch.setattr("apps.accounts.session.current_account", read_then_drop)

    goes_to(send(client, ALL), LIST)

    assert revoked() == set()
    assert session_key(client) == before


def test_the_cut_never_moves_back():
    owner = Account.objects.create()
    later = timezone.now() + timedelta(hours=1)
    Account.objects.filter(pk=owner.pk).update(sessions_valid_after=later)

    dropped = devices.disconnect_all(
        owner.id, later.timestamp() + 1, authenticated_at=timezone.now()
    )

    assert dropped == later
    assert Account.objects.get(pk=owner.pk).sessions_valid_after == later


@pytest.mark.django_db(transaction=True)
def test_disconnect_all_waits_for_an_exchange_in_flight_and_catches_it():
    owner = Account.objects.create()
    subscribe(owner)
    signed_at = timezone.now().timestamp()
    released = threading.Event()
    seen, failures = [], []

    def clock():
        seen.append(released.is_set())
        return timezone.now()

    def run():
        try:
            devices.disconnect_all(
                owner.id, signed_at, clock=clock, authenticated_at=timezone.now()
            )
        except Exception as error:  # noqa: BLE001 - a falha vai para a asserção
            failures.append(repr(error))
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        # O que uma troca e um consentimento em voo gravam, ainda sem `commit`.
        Account.objects.select_for_update(no_key=True).get(pk=owner.pk)
        row = device(owner, 1)
        code = issue_code(
            owner.id, signed_at, DEVICE, CHALLENGE, REDIRECT, authenticated_at=timezone.now()
        )
        thread.start()
        blocked = _wait_for_blocked(1, 3)
        released.set()
    thread.join(15)

    assert blocked and not failures, failures
    row.refresh_from_db()
    assert row.revoked_at is not None
    assert AuthorizationCode.objects.get(code_hash=hash_token(code)).used_at is not None
    assert seen == [True]
